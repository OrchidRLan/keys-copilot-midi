"""One temporary MIDI output for the Quest wheel. Never opens an input."""

import threading
import time
from collections import Counter

import mido

from .layout import integer
from .portable import ROLAND, SYNTH, Setup, synth_port


def _number(value, low, high):
    # Comparisons reject infinities and NaN, and the type check excludes bool.
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"Expected a number in {low}..{high}")
    return value


def _events(notes, bpm):
    """Validate the entire request before sending even a program change."""
    beat = 60 / _number(bpm, 20, 999)
    if not isinstance(notes, list) or not 1 <= len(notes) <= 4096:
        raise ValueError("Supply 1 to 4096 notes.")
    events = []
    for row in notes:
        if not isinstance(row, dict) or type(row.get("mute", False)) is not bool:
            raise ValueError("Invalid note or mute flag.")
        pitch = integer(row.get("pitch"))
        velocity = integer(row.get("velocity", 100))
        start = _number(row.get("start_time"), 0, 2000) * beat
        end = start + _number(row.get("duration"), 0, 2000) * beat
        # A beat calculated as 0.1 + 0.2 must sort with a new attack at 0.3.
        start, end = round(start, 6), round(end, 6)
        if not start < end <= 120:
            raise ValueError(
                "Note duration must be positive and playback at most 120 seconds."
            )
        if not row.get("mute") and velocity:
            events.extend(((start, velocity, pitch), (end, 0, pitch)))
    if not events:
        raise ValueError("No audible notes on this track.")
    # Release a previous voice before reattacking it at the same time.
    return sorted(events)


class QuestOutput:
    """Serialize audition, selection and playback on the explicitly chosen device."""

    def __init__(self, midi=mido):
        self.midi = midi
        self.error = None
        self._lock = threading.RLock()
        self._port = None
        self._clip = None
        self._active = Counter()
        self._selected = {}

    def preview(self, config, seconds=0.72):
        """Play one C4, restoring the last known program on this port and channel."""
        duration = _number(seconds, 0.01, 5)
        self._start(config, [(0, 78, 60), (duration, 0, 60)])

    def play(self, config, notes, bpm):
        """Schedule supplied beat positions and return the audible length in seconds."""
        events = _events(notes, bpm)
        self._start(config, events, clip=True)
        return events[-1][0]

    def _connected(self, port):
        try:
            return self.midi.get_output_names().count(port) == 1
        except (OSError, RuntimeError, ValueError) as exc:
            self.error = str(exc)
            return False

    def status(self):
        """Only a naturally finished clip keeps its identity after the port closes."""
        with self._lock:
            if self._clip and not self._connected(self._clip):
                self.stop()
            valid = self._clip is not None and self.error is None
            return {
                "playing": valid and self._port is not None,
                "completed": valid and self._port is None,
            }

    def select(self, config):
        """Apply and remember the selected bank/program without holding the port."""
        self._start(config, [])

    def _start(self, config, events, *, clip=False):
        if not isinstance(config, Setup) or config.sound not in (SYNTH, ROLAND):
            raise ValueError("Select Windows instruments or GO:KEYS.")
        if config.sound == ROLAND and synth_port([config.output]):
            raise ValueError("Select the keyboard's MIDI output.")
        route = config.route()
        key = (route.port, route.channel)
        with self._lock:
            if self.midi.get_output_names().count(route.port) != 1:
                raise ValueError(
                    "MIDI output missing or ambiguous. Refresh the sound list."
                )
            self.stop()
            self.error = None
            self._cancel = threading.Event()
            self._channel = route.channel - 1
            self._restore = self._selected.get(key)
            self._port = self.midi.open_output(route.port)
            self._clip = route.port if clip else None
            try:
                for msg in route.setup():
                    self._port.send(msg)
                if not events:
                    self._selected[key] = route
                    self._restore = None
                    self.stop()
                    return
                if route == self._restore:
                    self._restore = None
                start = time.monotonic()
                # Initial note failures must be visible to the wheel immediately.
                first = 0
                while events[first][0] == 0:
                    self._emit(*events[first][1:])
                    first += 1
                threading.Thread(
                    target=self._run,
                    args=(self._cancel, start, events[first:]),
                    daemon=True,
                ).start()
            except Exception:
                self.stop()
                raise

    def _emit(self, velocity, pitch):
        # Coalesce overlapping instances of the same pitch into one MIDI voice.
        if velocity:
            if not self._active[pitch]:
                self._port.send(
                    mido.Message(
                        "note_on", channel=self._channel, note=pitch, velocity=velocity
                    )
                )
            self._active[pitch] += 1
        elif self._active[pitch] == 1:
            self._off(pitch)
            del self._active[pitch]
        else:
            self._active[pitch] -= 1

    def _off(self, pitch):
        self._port.send(
            mido.Message("note_off", channel=self._channel, note=pitch, velocity=0)
        )

    def _run(self, cancel, start, events):
        finished = False
        try:
            for offset, velocity, pitch in events:
                if cancel.wait(start + offset - time.monotonic()):
                    return
                with self._lock:
                    if cancel.is_set():
                        return
                    self._emit(velocity, pitch)
            finished = True
        except (OSError, RuntimeError, ValueError) as exc:
            with self._lock:
                if not cancel.is_set():
                    self.error = str(exc)
        finally:
            with self._lock:
                if not cancel.is_set():
                    clip = self._clip
                    self.stop()
                    # A failed note-off, program restore or port close is not success.
                    if (
                        finished
                        and clip
                        and self.error is None
                        and self._connected(clip)
                    ):
                        self._clip = clip

    def stop(self):
        """Cancel pending events, release only our notes, restore if known and close."""
        with self._lock:
            self._clip = None
            if self._port is None:
                return
            self._cancel.set()
            for pitch in self._active:
                try:
                    self._off(pitch)
                except (OSError, RuntimeError, ValueError) as exc:
                    self.error = str(exc)
            self._active.clear()
            try:
                if self._restore is not None:
                    for msg in self._restore.setup():
                        self._port.send(msg)
            except (OSError, RuntimeError, ValueError) as exc:
                self.error = str(exc)
            finally:
                port, self._port = self._port, None
                try:
                    port.close()
                except (OSError, RuntimeError, ValueError) as exc:
                    self.error = str(exc)
