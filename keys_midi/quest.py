"""Sound selection for a local XR host. One JSON request per line over stdio."""

import json
import secrets
import sys
from pathlib import Path
from threading import Thread

import mido

from . import live_setup
from .live import LiveClient
from .portable import ROLAND, SETTINGS, Setup, resolve, synth_port
from .quest_output import QuestOutput
from .roland import TONE_COUNT, load_catalog
from .sounds import (
    DAW,
    GO,
    WIN,
    go_port,
    live_sounds,
    roland_sounds,
    search,
    target,
    windows_sounds,
)


def _key(item):
    if item.source == WIN:
        return "gm:" + str(item.data["program"])
    if item.source == GO:
        return "go:" + item.data["code"]
    return "live:" + item.data["id"]


class QuestSounds:
    """The host owns the input and Set guard. This worker owns only temporary outputs."""

    def __init__(self, folder, midi=mido, output=None, live=None, automatic=True):
        self.folder = folder
        self.midi = midi
        self.output = output or QuestOutput(midi)
        self.windows = windows_sounds()
        self.roland = roland_sounds(load_catalog(folder))
        self.live = live
        self.live_rows = []
        self.live_preview = False
        self.playing = None
        self.choices = {}
        self.items = {}
        self.busy = False
        self.automatic = automatic
        self.status = ""
        if automatic:
            self.refresh()

    def refresh(self):
        if self.busy:
            return
        self.busy = True

        def scan():
            try:
                client = LiveClient(token=live_setup.token_at(live_setup.library()))
                # Only the paired script can audition a browser item or change a track.
                # Don't recursively query the host bridge from its child process.
                if not client.token:
                    self.status = "Enable Live setup"
                    self.live_rows = []
                    return
                rows = client.scan(paired_only=True)
                self.live = client
                self.live_rows = live_sounds(
                    [r for r in rows if r.get("can_preview") or r.get("can_apply")]
                )
                self.status = client.status if self.live_rows else "Update Live setup"
            except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                self.live_rows = []
                self.status = "Live unavailable"
            finally:
                self.busy = False

        def download():
            try:
                self.roland = roland_sounds(load_catalog(self.folder, download=True))
            except (OSError, ValueError, RuntimeError):
                pass  # Keep the verified starter entries when offline.
            finally:
                self._downloading = False

        Thread(target=scan, daemon=True).start()
        if len(self.roland) < TONE_COUNT and not getattr(self, "_downloading", False):
            self._downloading = True
            Thread(target=download, daemon=True).start()

    def ports(self):
        ports = self.midi.get_output_names()
        try:
            setup = Setup.load(self.folder / SETTINGS)
            if setup.sound == ROLAND:
                return ports, resolve(setup.output, ports)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return ports, go_port(ports)

    @staticmethod
    def flags(item, track, ports, roland):
        if item.source == WIN:
            ok = bool(synth_port(ports))
            return ok, ok, item.info if ok else "GS offline"
        if item.source == GO:
            if item.data.get("ambiguous"):
                return False, False, "Address conflict"
            return (
                bool(roland),
                bool(roland),
                item.data["code"] if roland else "Connect GO:KEYS",
            )
        data = item.data
        same = data.get("kind") != "preset" or data.get("track") == track
        ok = bool(data.get("can_apply") and same)
        return (
            ok,
            bool(data.get("can_preview")),
            data["category"] if ok else "Preview only",
        )

    def catalog(self, track, query=""):
        ports, go = self.ports()
        rows = self.windows + self.roland + self.live_rows
        self.items = {_key(r): r for r in rows}
        entries = []
        for item in search(rows, query):
            use, preview, hint = self.flags(item, track, ports, go)
            if use or preview or item.source != DAW:
                entries.append(
                    [_key(item), item.source, item.name[:112], hint[:40], use, preview]
                )
        return {"items": entries, "busy": self.busy, "status": self.status}

    def stop(self):
        self.playing = None
        self.output.stop()
        if self.live_preview:
            self.live_preview = False
            self.live.stop_preview()

    def request(self, command):
        op = command["op"]
        track = command.get("track", "")
        if not isinstance(track, str) or len(track) > 128:
            raise ValueError("Invalid track")
        if op == "stop":
            self.stop()
            return {}
        if op == "catalog":
            if command.get("refresh") is True and self.automatic:
                self.stop()
                self.refresh()
            query = command.get("query", "")
            if not isinstance(query, str) or len(query) > 64:
                raise ValueError("Use a shorter search.")
            return self.catalog(track, query)
        if not track.strip():
            raise ValueError("Choose a named track.")
        document = command.get("document", "")
        key = command.get("id", "")
        if (
            not isinstance(document, str)
            or len(document) > 128
            or (op != "preview" and not document.strip())
            or not isinstance(key, str)
            or len(key) > 192
            or (op != "clear" and not key.strip())
        ):
            raise ValueError("Invalid document or sound ID")
        scope = (document, track)
        if op == "status":
            if self.playing != (scope, key):
                return {"completed": False, "playing": False}
            return self.output.status()
        if op == "clear":
            self.stop()
            self.choices.pop(scope, None)
            return {}
        if op == "play":
            if self.choices.get(scope) != key:
                raise ValueError("Select this sound again.")
            item = self.items[key]
            ports, go = self.ports()
            self.stop()
            seconds = self.output.play(
                target(item, ports, go), command["notes"], command["bpm"]
            )
            playback = secrets.token_hex(16)
            self.playing = (scope, playback)
            return {"seconds": seconds, "playback": playback}
        if op not in ("preview", "apply"):
            raise ValueError("Unknown wheel action.")
        item = self.items.get(key)
        if item is None:
            raise ValueError("Refresh the sound list.")
        ports, go = self.ports()
        use, preview, hint = self.flags(item, track, ports, go)
        if not (preview if op == "preview" else use):
            raise ValueError(hint or "Sound unavailable")
        self.stop()
        if op == "preview":
            if item.source == DAW:
                self.live.preview(item.data)
                self.live_preview = True
            else:
                self.output.preview(target(item, ports, go))
        elif item.source == DAW:
            self.live.apply_to_track(item.data, track)
            self.choices.pop(scope, None)
        else:
            self.output.select(target(item, ports, go))
            self.choices[scope] = key
        return {"id": key, "source": item.source, "name": item.name, "track": track}


def serve():
    folder = (
        Path(sys.executable).parent.parent
        if getattr(sys, "frozen", False)
        else Path.cwd()
    )
    service = QuestSounds(folder)
    try:
        for line in sys.stdin.buffer:
            try:
                request = json.loads(line)
                if len(line) > 1048576 or not isinstance(request, dict):
                    raise ValueError("Invalid sound request.")
                result = {"ok": True, "result": service.request(request)}
            except Exception as exc:  # noqa: BLE001 - one error response per request, including driver errors.
                result = {"ok": False, "error": str(exc)[:200] or "Sound unavailable"}
            print(json.dumps(result, separators=(",", ":")), flush=True)
    finally:
        service.stop()
