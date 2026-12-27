# ruff: noqa: N999
"""Keys Copilot Sounds — optional Live 12 control surface for Windows.

Install beside pairing.key in the User Library's Remote Scripts folder.
All Live API calls run on the control surface's display tick, never in the
socket worker. Requests can reference only objects from the current scan.
"""

import hmac
import json
import os
import queue
import re
import socket
import threading
import time
from collections import deque

from _Framework.ControlSurface import ControlSurface

ADDRESS = ("127.0.0.1", 9878)
ROOTS = ("plugins", "sounds", "instruments")


def create_instance(c_instance):
    return KeysCopilotSounds(c_instance)


def _read(obj, key, default=None):
    try:
        return getattr(obj, key, default)
    except (RuntimeError, AttributeError):
        return default


def _route(track):
    source = _read(_read(track, "input_routing_type"), "display_name", "")
    channel = _read(_read(track, "input_routing_channel"), "display_name", "")
    match = re.fullmatch(
        r"(?:Ch(?:annel)?\.?\s*)?([1-9]|1[0-6])", channel.strip(), re.IGNORECASE
    )
    return source, int(match.group(1)) if match else None


def _instruments(track):
    if track.has_midi_input:
        for device in track.devices:
            if int(device.type) == 1:
                yield device


def _title(name):
    return re.sub(
        r"\.(adv|adg|vst3|dll|aupreset|vstpreset)$", "", name, flags=re.IGNORECASE
    ).strip()


def _track_entry(track, device):
    port, channel = _route(track)
    return {
        "name": device.name,
        "category": "Live Set",
        "kind": "track",
        "track": track.name,
        "detail": track.name,
        "port": port,
        "channel": channel,
        "can_preview": False,
        "can_use": True,
        "can_apply": False,
    }


def _children(node):
    items = _read(node, "iter_children")
    if items is None:
        items = _read(node, "children", ())
    return items() if callable(items) else items


def _instrument_item(item, category):
    """Older Live versions don't identify instruments in the mixed Plugins tree."""
    marked = _read(item, "is_instrument")
    if marked is not None:
        return bool(marked)
    if category not in ("Sounds", "Instruments"):
        return False
    return item.name.lower().endswith((".adg", ".adv")) or (
        category == "Instruments" and bool(_read(item, "is_device", False))
    )


def _chain(track):
    return tuple((device, device.name) for device in track.devices)


class Catalog:
    """Short-lived references. Refresh invalidates every outstanding object ID."""

    def __init__(self, song, browser):
        self.song = song
        self.browser = browser
        self.scan_id = os.urandom(8).hex()
        self.targets = {}
        self.tracks = {}
        self.preset_sources = {}
        self.partial = False
        self.stream = self._walk()

    def _add(self, row, reference):
        row["id"] = self.scan_id + "-" + str(len(self.targets))
        self.targets[row["id"]] = (row, reference)
        return row

    def _walk(self):
        presets = []
        for track in tuple(self.song.tracks):
            try:
                # Keep references as well as names. A replacement track with the
                # same label must not inherit an outstanding selection.
                name = track.name
                if name in self.tracks:
                    self.tracks[name] = None
                elif track.has_midi_input:
                    self.tracks[name] = (track, _chain(track))
                else:
                    self.tracks[name] = None
                for device in _instruments(track):
                    row = _track_entry(track, device)
                    names = tuple(_read(device, "presets", ()) or ())
                    index = _read(device, "selected_preset_index", -1)
                    if isinstance(index, int) and 0 <= index < len(names):
                        row["detail"] = track.name + " · " + str(names[index])
                    yield self._add(row, (track, device))
                    if names:
                        presets.append((track, device, names))
            except (AttributeError, TypeError, RuntimeError):
                self.partial = True
            yield None

        pending = deque()
        for key in ROOTS:
            node = _read(self.browser, key)
            if node is not None:
                pending.append((node, key, 0))
            else:
                self.partial = True
        plugins = {}
        seen = set()
        expanded = set()
        while pending:
            node, path, level = pending.popleft()
            try:
                for child in _children(node):
                    yield None
                    name = child.name
                    uri = _read(child, "uri", "")
                    key = uri or path + "/" + name
                    if (
                        key not in expanded
                        and level < 8
                        and (
                            _read(child, "is_folder", False)
                            or _read(child, "is_device", False)
                            or not _read(child, "is_loadable", False)
                        )
                    ):
                        expanded.add(key)
                        pending.append((child, path + "/" + name, level + 1))
                    if key in seen or not _read(child, "is_loadable", False):
                        continue
                    if _read(child, "is_instrument") is False and _read(
                        child, "is_device"
                    ):
                        continue
                    seen.add(key)
                    category = path.split("/")[0].title()
                    if category == "Plugins":
                        plugins.setdefault(_title(name).casefold(), []).append(child)
                    row = {
                        "name": _title(name),
                        "category": category,
                        "kind": "browser",
                        "track": "",
                        "detail": path,
                        "port": "",
                        "channel": None,
                        "can_use": True,
                        "can_apply": _instrument_item(child, category),
                        "can_preview": callable(_read(self.browser, "preview_item")),
                    }
                    yield self._add(row, (child, uri, None))
            except (AttributeError, RuntimeError, TypeError):
                self.partial = True
            yield None

        # Desktop "Add track" needs a unique plug-in. A track-specific request
        # can instead set an exposed preset on its own original plug-in.
        for track, device, names in presets:
            try:
                plugin_name = device.name
                candidates = plugins.get(_title(plugin_name).casefold(), [])
                target = candidates[0] if len(candidates) == 1 else None
                for index, name in enumerate(names):
                    if not isinstance(name, str) or not name.strip():
                        continue
                    row = {
                        "name": name,
                        "category": "Plugin presets",
                        "kind": "preset",
                        "track": track.name,
                        "detail": track.name + " · " + plugin_name,
                        "port": "",
                        "channel": None,
                        "can_preview": False,
                        "can_use": target is not None,
                        "can_apply": isinstance(
                            _read(device, "selected_preset_index"), int
                        ),
                    }
                    self._add(row, (target, _read(target, "uri", ""), index))
                    self.preset_sources[row["id"]] = (track, device)
                    yield row
            except (RuntimeError, AttributeError):
                self.partial = True

    def batch(self):
        # Yield control to Live frequently even with a large sound library.
        deadline = time.monotonic() + 0.014
        batch = []
        more = True
        while len(batch) < 300 and time.monotonic() < deadline:
            try:
                row = next(self.stream)
            except StopIteration:
                more = False
                break
            if row:
                batch.append(row)
            if len(self.targets) >= 50000:
                more = False
                self.partial = True
                break
        return {
            "scan": self.scan_id,
            "items": batch,
            "more": more,
            "partial": self.partial,
        }

    def lookup(self, key, action):
        if not isinstance(key, str) or key not in self.targets:
            raise RuntimeError("Live changed. Rescan before choosing a sound.")
        row, ref = self.targets[key]
        if not row["can_" + action]:
            raise RuntimeError("Live cannot perform this action on the selected item.")
        if row["kind"] == "track":
            track, device = ref
            if (
                track not in self.song.tracks
                or device not in track.devices
                or track.name != row["track"]
                or device.name != row["name"]
            ):
                raise RuntimeError("Track or device changed. Scan again.")
        elif row["kind"] != "preset" or action != "apply":
            item, uri, index = ref
            if (
                not _read(item, "is_loadable", False)
                or _read(item, "uri", "") != uri
                or (index is None and _title(item.name) != row["name"])
                or (action == "apply" and not _instrument_item(item, row["category"]))
            ):
                raise RuntimeError("Browser item changed. Scan again.")
        return row, ref

    def _target(self, name):
        if not isinstance(name, str) or not name.strip() or len(name) > 128:
            raise RuntimeError("Choose a named MIDI track in Live.")
        matches = [t for t in self.song.tracks if t.name == name]
        snapshot = self.tracks.get(name)
        if len(matches) != 1 or snapshot is None or not matches[0].has_midi_input:
            raise RuntimeError("Choose one unique MIDI track and scan Live again.")
        track = matches[0]
        if snapshot != (track, _chain(track)):
            raise RuntimeError("Track or device changed. Scan again.")
        if _read(track, "is_frozen", False):
            raise RuntimeError("Unfreeze this track in Live first.")
        if (
            self.song.is_playing
            or _read(self.song, "record_mode", False)
            or _read(self.song, "session_record", False)
        ):
            raise RuntimeError("Stop playback and recording before changing a track.")
        if _read(self.browser, "hotswap_target") is not None:
            raise RuntimeError("Exit Live Hot-Swap mode before changing a track.")
        return track

    def _load_instrument(self, track, item, name):
        before = tuple(_instruments(track))
        if len(before) > 1:
            raise RuntimeError("Choose a track with a single instrument.")
        original = tuple(d for d in track.devices if int(d.type) != 1)
        previous = self.song.view.selected_track
        label = track.name
        try:
            self.song.view.selected_track = track
            # Select the top-level instrument, never a child of a rack.
            if before:
                self.song.view.select_device(before[0])
            if (
                self.song.view.selected_track != track
                or _read(self.browser, "hotswap_target") is not None
            ):
                raise RuntimeError("Live could not select the target track.")
            self.browser.load_item(item)
            # Never remove a device or call global Undo on a rejected load.
            if track.name != label:
                track.name = label
            after = tuple(_instruments(track))
            if (
                len(after) != 1
                or tuple(d for d in track.devices if int(d.type) != 1) != original
                or (after == before and _title(after[0].name) != name)
            ):
                raise RuntimeError(
                    "Live did not confirm the instrument. Check the track before retrying."
                )
        finally:
            if (
                previous is not None
                and self.song.view.selected_track == track
                and previous != track
            ):
                self.song.view.selected_track = previous

    def apply(self, key, track_name):
        """Apply a wheel selection. Never create or delete a track or touch clips."""
        row, ref = self.lookup(key, "apply")
        track = self._target(track_name)
        item, _, index = ref
        if row["kind"] == "preset":
            source, device = self.preset_sources[key]
            if (
                source != track
                or device not in track.devices
                or row["track"] != track_name
            ):
                raise RuntimeError("Choose an exposed preset from this track.")
            names = _read(device, "presets", ())
            if index >= len(names) or names[index] != row["name"]:
                raise RuntimeError("Plug-in preset list changed. Scan again.")
            device.selected_preset_index = index
            if device.selected_preset_index != index:
                raise RuntimeError("The plug-in did not accept the selected preset.")
        elif row["kind"] == "browser":
            self._load_instrument(track, item, row["name"])
        else:
            raise RuntimeError("Choose a Live instrument or preset.")
        self.tracks[track_name] = (track, _chain(track))
        return {"name": row["name"], "track": track_name}

    def use(self, key):
        row, ref = self.lookup(key, "use")
        if row["kind"] == "track":
            self.song.view.selected_track = ref[0]
            return self._add(_track_entry(*ref), ref)
        if self.song.is_playing or _read(self.song, "record_mode", False):
            raise RuntimeError("Stop playback and recording before adding a track.")
        if _read(self.browser, "hotswap_target") is not None:
            raise RuntimeError("Exit Live Hot-Swap mode before adding a track.")
        item, _, index = ref
        song = self.song
        previous = song.view.selected_track
        before = tuple(song.tracks)
        song.create_midi_track(-1)
        if len(song.tracks) != len(before) + 1 or tuple(song.tracks)[:-1] != before:
            raise RuntimeError("Live track list changed. Check Live before retrying.")
        added = song.tracks[len(before)]
        try:
            song.view.selected_track = added
            if (
                song.view.selected_track != added
                or added.devices
                or _read(self.browser, "hotswap_target") is not None
            ):
                raise RuntimeError("Live did not select an empty MIDI track.")
            self.browser.load_item(item)
            device = next(_instruments(added), None)
            if device is None:
                raise RuntimeError(
                    "No instrument loaded. Check the plug-in or choose an instrument."
                )
            if index is not None:
                names = _read(device, "presets", ())
                if index >= len(names) or names[index] != row["name"]:
                    raise RuntimeError("Plug-in preset list changed. Scan again.")
                device.selected_preset_index = index
                if device.selected_preset_index != index:
                    raise RuntimeError(
                        "The plug-in did not accept the selected preset."
                    )
            return self._add(_track_entry(added, device), (added, device))
        except Exception:
            # This method runs atomically on the Live thread. Roll back only
            # our own empty-of-music track and only if the Set still matches.
            if (
                tuple(song.tracks) == before + (added,)
                and not song.is_playing
                and not any(slot.has_clip for slot in added.clip_slots)
                and not _read(added, "arrangement_clips", ())
            ):
                song.delete_track(len(before))
                if previous in song.tracks:
                    song.view.selected_track = previous
            raise


def _connection(conn, token, commands):
    """A fresh challenge per local connection. Never send the pairing key."""
    challenge = b"KC1 " + os.urandom(16).hex().encode()
    conn.settimeout(2)
    conn.sendall(challenge + b"\n")
    with conn.makefile("rb") as stream:
        line = stream.readline(1025)
    if len(line) > 1024 or not line.endswith(b"\n"):
        return
    tag, _, payload = line[:-1].partition(b" ")
    expected = hmac.new(token, challenge + payload, "sha256").hexdigest().encode()
    if not hmac.compare_digest(tag, expected):
        reply = {"ok": False, "error": "Live pairing failed."}
    else:
        action, value = json.loads(payload)
        if not isinstance(action, str) or not isinstance(value, str):
            return
        ready = queue.Queue(maxsize=1)
        commands.put_nowait((action, value, time.monotonic() + 2, ready))
        reply = ready.get(timeout=9 if action in ("use", "apply") else 3)
    conn.sendall(json.dumps(reply).encode() + b"\n")


def _serve(server, token, commands, stop):
    while not stop.is_set():
        try:
            conn, _ = server.accept()
        except TimeoutError:
            continue
        except OSError:
            break
        try:
            with conn:
                _connection(conn, token, commands)
        except (OSError, ValueError, TypeError, queue.Full, queue.Empty):
            continue


class KeysCopilotSounds(ControlSurface):
    def __init__(self, c_instance):
        super().__init__(c_instance)
        self._kc_commands = queue.Queue(maxsize=3)
        self._kc_stop = threading.Event()
        self._kc_catalog = None
        self._kc_preview_until = 0
        self._kc_socket = socket.socket()
        try:
            with open(
                os.path.join(os.path.dirname(__file__), "pairing.key"), "rb"
            ) as file:
                token = file.read(128).strip()
            if not re.fullmatch(rb"[a-fA-F0-9]{64}", token):
                raise ValueError("Missing pairing key")
            self._kc_socket.bind(ADDRESS)
            self._kc_socket.listen(4)
            self._kc_socket.settimeout(0.5)
            thread = threading.Thread(
                target=_serve,
                args=(self._kc_socket, token, self._kc_commands, self._kc_stop),
                daemon=True,
            )
            thread.start()
            self.show_message("Keys Copilot Sounds ready")
        except (OSError, ValueError, RuntimeError) as exc:
            self._kc_socket.close()
            self.log_message("Keys Copilot Sounds: " + str(exc))
            self.show_message(
                "Keys Copilot Sounds could not start. Check pairing and port 9878."
            )

    def _kc_stop_preview(self):
        if self._kc_preview_until:
            self._kc_preview_until = 0
            self.application().browser.stop_preview()

    def _kc_call(self, action, value):
        if action == "scan":
            self._kc_catalog = Catalog(self.song(), self.application().browser)
            return self._kc_catalog.batch()
        if action == "stop":
            self._kc_stop_preview()
            return {}
        catalog = self._kc_catalog
        if not catalog or catalog.song != self.song():
            raise RuntimeError("Scan Live again to refresh the catalog.")
        if action == "next" and value == catalog.scan_id:
            return catalog.batch()
        if action == "preview":
            _, ref = catalog.lookup(value, action)
            self._kc_stop_preview()
            catalog.browser.preview_item(ref[0])
            self._kc_preview_until = time.monotonic() + 4
            return {}
        if action == "use":
            self._kc_stop_preview()
            return catalog.use(value)
        if action == "apply":
            self._kc_stop_preview()
            key, track_name = json.loads(value)
            return catalog.apply(key, track_name)
        raise RuntimeError("Scan Live again to refresh the catalog.")

    def update_display(self):
        super().update_display()
        if self._kc_preview_until and self._kc_preview_until <= time.monotonic():
            try:
                self._kc_stop_preview()
            except RuntimeError:
                pass
        try:
            action, value, deadline, ready = self._kc_commands.get_nowait()
        except queue.Empty:
            return
        if deadline < time.monotonic():
            return
        try:
            result = self._kc_call(action, value)
            ready.put_nowait({"ok": True, "result": result})
        except Exception as exc:  # noqa: BLE001 - prevent Live host errors escaping the display callback.
            ready.put_nowait(
                {"ok": False, "error": str(exc)[:180] or "Check the Live browser."}
            )

    def disconnect(self):
        self._kc_stop.set()
        self._kc_socket.close()
        self._kc_catalog = None
        try:
            self._kc_stop_preview()
        finally:
            super().disconnect()
