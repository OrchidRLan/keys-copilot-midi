"""Local Live sound discovery. The paired surface is optional.

Existing AbletonMCP and Keys bridge connections are strictly read-only. Only
the paired surface accepts a preview, adding a track, or changing an existing
track's instrument.
Call from a worker thread. Live returns browser results in bounded batches.
"""

import hmac
import json
import re
import socket
import time
from collections import deque

HOST = "127.0.0.1"
SURFACE, MCP, BRIDGE = 9878, 9877, 9000
LIMIT = 12 * 1024 * 1024
ROOTS = ("plugins", "sounds", "instruments")


def _line(stream):
    data = stream.readline(LIMIT + 1)
    if not data.endswith(b"\n") or len(data) > LIMIT:
        raise RuntimeError("Incomplete response from Live. Scan again.")
    return data


def _paired(token, action, value=""):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", token):
        raise RuntimeError("Install and enable KeysCopilotSounds in Live first.")
    with socket.create_connection((HOST, SURFACE), timeout=0.45) as sock:
        sock.settimeout(11 if action in ("use", "apply") else 4)
        with sock.makefile("rb") as stream:
            challenge = _line(stream).strip()
            if not re.fullmatch(rb"KC1 [0-9a-f]{32}", challenge):
                raise RuntimeError("Port 9878 is busy. Check the Live control surface.")
            payload = json.dumps([action, value]).encode()
            tag = hmac.new(token.encode("ascii"), challenge + payload, "sha256")
            sock.sendall(tag.hexdigest().encode() + b" " + payload + b"\n")
            response = json.loads(_line(stream))
    if not isinstance(response, dict) or not response.get("ok"):
        raise RuntimeError(
            response.get("error", "Live request failed.")
            if isinstance(response, dict)
            else "Unexpected response from Live."
        )
    return response["result"]


class _Reader:
    """Read one response at a time, skipping unsolicited legacy bridge events."""

    def __init__(self, sock, bridge):
        self.sock = sock
        self.bridge = bridge
        self.serial = 0

    def read(self, cmd, **params):
        if cmd not in (
            "get_session_info",
            "get_track_info",
            "get_browser_items_at_path",
        ):
            raise ValueError("Read-only connection.")
        packet = {"type": cmd, "params": params}
        self.serial += 1
        if self.bridge:
            packet.update(cmd="ableton", id=self.serial)
        self.sock.sendall(json.dumps(packet).encode() + (b"\n" if self.bridge else b""))
        buf = bytearray()
        deadline = time.monotonic() + 3
        received = 0
        while received < LIMIT and time.monotonic() < deadline:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("Live closed the connection.")
            received += len(chunk)
            buf.extend(chunk)
            if self.bridge:
                while b"\n" in buf:
                    line, _, buf = buf.partition(b"\n")
                    obj = json.loads(line)
                    if obj.get("id") == self.serial:
                        if not obj.get("ok"):
                            raise RuntimeError(obj.get("error", "No Live response."))
                        return obj["result"]
            else:
                try:
                    obj = json.loads(buf)
                except ValueError:
                    continue
                if obj.get("status") != "success":
                    raise RuntimeError(obj.get("message", "No Live response."))
                return obj["result"]
        raise RuntimeError("Live took too long to return the catalog.")


def _fallback_row(key, name, category, kind, track=""):
    return {
        "id": key,
        "name": name,
        "category": category,
        "kind": kind,
        "track": track,
        "detail": track or category,
        "port": "",
        "channel": None,
        "can_use": False,
        "can_preview": False,
        "can_apply": False,
    }


def _track_rows(track):
    if not track.get("is_midi_track"):
        return
    for i, device in enumerate(track.get("devices", [])):
        cls = str(device.get("class_name", ""))
        kind = device.get("type")
        # AbletonMCP's classifier can report even a stock synth as unknown.
        if kind in ("audio_effect", "midi_effect") or cls.startswith(
            ("AudioEffect", "MidiEffect")
        ):
            continue
        if not (
            kind in ("instrument", "drum_machine", "rack")
            or cls.startswith(
                ("Instrument", "Plugin", "DrumGroup", "MxDeviceInstrument")
            )
            or cls
            in {
                "OriginalSimpler",
                "MultiSampler",
                "Operator",
                "StringStudio",
                "UltraAnalog",
                "Collision",
                "LoungeLizard",
                "Drift",
                "Meld",
            }
        ):
            continue
        title = device.get("name") or cls
        if title:
            yield _fallback_row(
                f"read:{track['index']}:{i}", title, "Live Set", "track", track["name"]
            )


def _fallback(read, emit, deadline):
    session = read("get_session_info")
    total = int(session["track_count"])
    for i in range(total):
        if time.monotonic() >= deadline:
            return False
        track = read("get_track_info", track_index=i)
        emit(list(_track_rows(track)))
    paths = deque(ROOTS)
    seen = set()
    visited = set()
    complete = True
    while paths:
        if time.monotonic() >= deadline or len(visited) >= 350:
            return False
        path = paths.popleft()
        if path in visited:
            continue
        visited.add(path)
        response = read("get_browser_items_at_path", path=path)
        if response.get("error"):
            complete = False
            continue
        batch = []
        for row in response.get("items", []):
            name = row.get("name", "")
            if not name:
                continue
            if row.get("is_folder") and "/" not in name and path.count("/") < 7:
                paths.append(path + "/" + name)
            if not row.get("is_loadable") or row.get("is_instrument") is False:
                continue
            key = row.get("uri") or path + "/" + name
            if key in seen:
                continue
            seen.add(key)
            category = path.split("/")[0].title()
            name = re.sub(
                r"\.(adv|adg|vst3|dll|aupreset|vstpreset)$",
                "",
                name,
                flags=re.IGNORECASE,
            ).strip()
            item = _fallback_row("read:" + key, name, category, "browser")
            item["detail"] = path
            batch.append(item)
        emit(batch)
    return complete


class LiveClient:
    def __init__(self, token=""):
        self.token = token.strip()
        self.status = "Live not scanned."

    def scan(self, on_progress=None, *, paired_only=False):
        """Return rows and optionally deliver each new batch as it becomes available."""
        results = []

        def emit(batch):
            if batch:
                results.extend(batch)
                if on_progress:
                    on_progress(batch)

        errors = []
        if self.token:
            try:
                response = _paired(self.token, "scan")
                deadline = time.monotonic() + 25
                while True:
                    emit(response["items"])
                    if not response.get("more") or time.monotonic() >= deadline:
                        partial = response.get("more") or response.get("partial")
                        self.status = (
                            "Live · "
                            + str(len(results))
                            + " entries"
                            + (" · partial scan" if partial else "")
                        )
                        return results
                    response = _paired(self.token, "next", response["scan"])
            except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
                errors.append(str(exc))
                if results:
                    self.status = "Live · partial scan. Rescan to refresh."
                    return results
        for port in () if paired_only else (MCP, BRIDGE):
            try:
                with socket.create_connection((HOST, port), timeout=0.42) as sock:
                    sock.settimeout(2.5)
                    read = _Reader(sock, port == BRIDGE).read
                    complete = _fallback(read, emit, time.monotonic() + 40)
                self.status = "Live · read only" + (
                    "" if complete else " · partial scan"
                )
                return results
            except (
                OSError,
                ValueError,
                RuntimeError,
                KeyError,
                TypeError,
                AttributeError,
            ) as exc:
                errors.append(str(exc))
                if results:
                    self.status = "Live · read only · partial scan"
                    return results
        self.status = "Open Live and enable KeysCopilotSounds in MIDI settings."
        if errors and "pairing" in errors[0].lower():
            self.status = (
                "Live pairing failed. Reinstall KeysCopilotSounds and restart Live."
            )
        raise RuntimeError(self.status)

    def _perform(self, action, item=None, track_name=None):
        if item is not None and (not item.get("can_" + action) or not item.get("id")):
            raise RuntimeError("This Live item is read only or unavailable.")
        value = item["id"] if item else ""
        if action == "apply":
            if (
                not isinstance(track_name, str)
                or not track_name.strip()
                or len(track_name) > 128
            ):
                raise RuntimeError("Choose a named MIDI track in Live.")
            value = json.dumps([value, track_name], ensure_ascii=False)
        try:
            return _paired(self.token, action, value)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise RuntimeError("Connection lost. Check Live before retrying.") from exc

    def preview(self, item):
        return self._perform("preview", item)

    def stop_preview(self):
        return self._perform("stop")

    def use(self, item):
        return self._perform("use", item)

    def apply_to_track(self, item, track_name):
        """Apply a scanned instrument on a unique existing MIDI track."""
        return self._perform("apply", item, track_name)
