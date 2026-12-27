"""Shared performance state for direct MIDI, the XR bridge, and MCP."""

import time
from collections import deque
from dataclasses import asdict
from threading import RLock

import mido

from .layout import Layout, integer, label
from .routes import Route


class Engine:
    def __init__(
        self, layout=None, routes=None, channel=None, *, midi=mido, clock=time.monotonic
    ):
        self.layout = layout or Layout()
        self.routes = {}
        for name, spec in (routes or {}).items():
            if not isinstance(name, str) or not name.strip() or name == "monitor":
                raise ValueError("Use a unique nonempty sound name other than monitor")
            self.routes[name] = Route(**spec)
        self.channel = None if channel is None else integer(channel, 1, 16) - 1
        self.midi, self.clock = midi, clock
        self.lock = RLock()
        self.source = None
        self.route = "monitor"
        self.port = None
        self.sounding = set()
        self.down = {}
        self.pedals = set()
        self.history = deque(maxlen=64)
        self.error = None

    def catalog(self):
        return {k: asdict(v) for k, v in self.routes.items()}

    def select_connected(self, name):
        with self.lock:
            if name != "monitor" and self.source is None:
                raise ValueError("Connect an input first")
            return self.select(name)

    def select(self, name):
        with self.lock:
            if name == self.route:
                return self.route
            if name != "monitor":
                if name not in self.routes:
                    raise ValueError(
                        f"Unknown sound. Choose from {list(self.routes)} or monitor"
                    )
                target = self.routes[name]
                if target.kind != "hardware" and self.source == target.port:
                    raise ValueError(
                        "Choose a different output to avoid a MIDI feedback loop"
                    )
                if self.midi.get_output_names().count(target.port) != 1:
                    raise ValueError(f"Missing or ambiguous output: {target.port}")
            self._detach()
            if name != "monitor":
                candidate = self.midi.open_output(target.port)
                try:
                    for message in target.setup():
                        candidate.send(message)
                    if self.pedals:
                        candidate.send(
                            mido.Message(
                                "control_change",
                                channel=target.channel - 1,
                                control=64,
                                value=127,
                            )
                        )
                except Exception:
                    candidate.close()
                    raise
                self.port, self.route = candidate, name
            self.error = None
            return self.route

    def _detach(self):
        if self.port is None:
            return
        port, channel = self.port, self.routes[self.route].channel - 1
        self.port, self.route = None, "monitor"
        try:
            port.send(
                mido.Message("control_change", channel=channel, control=64, value=0)
            )
            for note in self.sounding:
                port.send(mido.Message("note_off", channel=channel, note=note))
        finally:
            self.sounding.clear()
            port.close()

    def reset(self):
        with self.lock:
            try:
                self._detach()
            finally:
                self.down.clear()
                self.pedals.clear()
                self.source = None

    def receive(self, msg):
        if msg.type not in ("note_on", "note_off", "control_change"):
            return
        if self.channel is not None and msg.channel != self.channel:
            return
        with self.lock:
            now = self.clock()
            ch = msg.channel
            if msg.type == "control_change":
                if msg.control in (120, 123):
                    self._clear_channel(ch)
                    return
                if msg.control not in (64, 121):
                    return
                if msg.control == 64 and msg.value >= 64:
                    self.pedals.add(ch)
                else:
                    self.pedals.discard(ch)
                msg = mido.Message(
                    "control_change", control=64, value=127 if self.pedals else 0
                )
            else:
                key = (ch, msg.note)
                if msg.type == "note_on" and msg.velocity:
                    if key in self.down:
                        self.history.append(self._note(key, self.down[key], now))
                    self.down[key] = (now, msg.velocity)
                    # Merge input channels onto one destination without accumulating voices.
                    if msg.note in self.sounding:
                        self._send(mido.Message("note_off", note=msg.note))
                else:
                    held = self.down.pop(key, None)
                    if not held:
                        return
                    self.history.append(self._note(key, held, now))
                    if msg.note not in self.sounding or any(
                        n == msg.note for _, n in self.down
                    ):
                        return
                    msg = mido.Message("note_off", note=msg.note, velocity=msg.velocity)
            self._send(msg)

    def _send(self, msg):
        if self.port is None:
            return
        try:
            self.port.send(msg.copy(channel=self.routes[self.route].channel - 1))
            if msg.type == "note_on":
                self.sounding.add(msg.note)
            elif msg.type == "note_off":
                self.sounding.discard(msg.note)
        except (OSError, RuntimeError) as exc:
            self.error = str(exc)
            self.sounding.clear()
            port, self.port, self.route = self.port, None, "monitor"
            port.close()

    def _clear_channel(self, ch):
        for channel, note in list(self.down):
            if channel == ch:
                self.receive(mido.Message("note_off", note=note, channel=ch))
        self.receive(mido.Message("control_change", control=64, channel=ch, value=0))

    def _note(self, key, held, now):
        channel, note = key
        start, velocity = held
        return {
            "note": note,
            "name": label(note),
            "channel": channel + 1,
            "velocity": velocity,
            "duration_ms": round((now - start) * 1000),
            "visible": self.layout.lowest
            <= note
            < self.layout.lowest + self.layout.count,
        }

    def state(self):
        with self.lock:
            now = self.clock()
            return {
                "source": self.source,
                "sound": self.route,
                "error": self.error,
                "sustain": bool(self.pedals),
                "held": [self._note(k, v, now) for k, v in self.down.items()],
                "recent": list(self.history)[-12:],
            }
