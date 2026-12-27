"""Exercise both wire protocols without opening Live or touching a user's Set."""

import hashlib
import importlib.util
import json
import secrets
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from keys_midi import live, live_setup

REMOTE = Path(__file__).resolve().parents[1] / "windows/KeysCopilotSounds/__init__.py"


def folder(*children):
    return SimpleNamespace(name="Folder", children=children, is_folder=True)


def item(name):
    return SimpleNamespace(
        name=name, uri="library:" + name, is_loadable=True, is_device=True
    )


def device():
    return SimpleNamespace(
        type=1, name="Test Synth", presets=["Quiet", "Bright"], selected_preset_index=0
    )


def track(name, *devices):
    return SimpleNamespace(
        name=name,
        devices=list(devices),
        has_midi_input=True,
        clip_slots=[],
        input_routing_type=SimpleNamespace(display_name="Keys port"),
        input_routing_channel=SimpleNamespace(display_name="Ch. 4"),
    )


class Song:
    def __init__(self):
        self.tracks = [
            track("Part 1", device(), SimpleNamespace(type=2, name="Delay")),
            track("Part 2"),
        ]
        self.view = SimpleNamespace(
            selected_track=self.tracks[1], select_device=self.select_device
        )
        self.is_playing = False

    def select_device(self, device):
        assert device in self.view.selected_track.devices
        self.selected_device = device

    def create_midi_track(self, index):
        assert index == -1
        self.tracks.append(track("New"))

    def delete_track(self, index):
        assert index == len(self.tracks) - 1
        self.tracks.pop()


class Browser:
    def __init__(self, song):
        self.song = song
        self.sounds = folder(item("Grand Piano.adg"))
        self.instruments = folder(item("Grand Piano.adg"), item("Bass"))
        self.plugins = folder(folder(item("Test Synth"), item("Filter")))
        self.audition = None

    def preview_item(self, entry):
        self.audition = entry.name

    def stop_preview(self):
        self.audition = None

    def load_item(self, entry):
        selected = self.song.view.selected_track
        if entry.name == "Filter":
            selected.devices.append(SimpleNamespace(type=2, name="Filter"))
        else:
            new = device()
            new.name = entry.name.removesuffix(".adg")
            for i, old in enumerate(selected.devices):
                if old.type == 1:
                    assert self.song.selected_device is old
                    selected.devices[i] = new
                    return
            selected.devices.append(new)


class Surface:
    def __init__(self, project):
        self.project = project
        self.browser = Browser(project)

    def application(self):
        return SimpleNamespace(browser=self.browser)

    def song(self):
        return self.project

    def show_message(self, message):
        pass

    def update_display(self):
        pass

    def disconnect(self):
        pass


@pytest.fixture
def paired(tmp_path, monkeypatch):
    """Loop back the actual Remote Script on an ephemeral port in a fake host."""
    monkeypatch.setitem(
        sys.modules,
        "_Framework.ControlSurface",
        SimpleNamespace(ControlSurface=Surface),
    )
    spec = importlib.util.spec_from_file_location("TestScript", REMOTE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    token = secrets.token_hex(32)
    (tmp_path / "pairing.key").write_text(token, encoding="ascii")
    module.__file__ = str(tmp_path / "__init__.py")
    module.ADDRESS = (live.HOST, 0)
    server = module.create_instance(Song())
    monkeypatch.setattr(live, "SURFACE", server._kc_socket.getsockname()[1])
    client = live.LiveClient(token)
    stop = threading.Event()

    def display():
        while not stop.wait(0.003):
            server.update_display()

    thread = threading.Thread(target=display, daemon=True)
    thread.start()
    try:
        yield client, server
    finally:
        stop.set()
        thread.join(timeout=1)
        server.disconnect()


def test_scan_preview_and_add_without_touching_the_original(paired):
    client, server = paired
    song = server.song()
    original = list(song.tracks)
    progress = []
    rows = client.scan(progress.extend)
    assert progress == rows
    assert len(rows) == 7
    by_name = {r["name"]: r for r in rows if r["kind"] != "track"}
    playing = next(r for r in rows if r["kind"] == "track")
    assert playing["channel"] == 4 and playing["port"] == "Keys port"
    assert playing["track"] == "Part 1" and "Quiet" in playing["detail"]
    assert "Delay" not in by_name
    client.preview(by_name["Grand Piano"])
    assert server.browser.audition == "Grand Piano.adg"
    client.stop_preview()
    assert server.browser.audition is None
    assert song.tracks == original and song.view.selected_track is original[1]
    client.use(playing)
    assert song.view.selected_track is original[0]
    result = client.use(by_name["Bright"])
    assert result["track"] == "New" and result["kind"] == "track"
    assert (
        song.tracks[:-1] == original
        and song.tracks[-1].devices[0].selected_preset_index == 1
    )
    assert original[0].devices[0].selected_preset_index == 0


def test_reject_stale_targets_hot_swap_and_effects(paired):
    client, server = paired
    song = server.song()
    original = list(song.tracks)
    rows = client.scan()
    playing = next(r for r in rows if r["kind"] == "track")
    effect = next(r for r in rows if r["name"] == "Filter")
    song.tracks[0].name = "Changed"
    with pytest.raises(RuntimeError, match="Track or device"):
        client.use(playing)
    server.browser.hotswap_target = object()
    with pytest.raises(RuntimeError, match="Hot-Swap"):
        client.use(effect)
    server.browser.hotswap_target = None
    song.is_playing = True
    with pytest.raises(RuntimeError, match="Stop playback"):
        client.use(effect)
    song.is_playing = False
    with pytest.raises(RuntimeError, match="No instrument"):
        client.use(effect)
    assert song.tracks == original and song.view.selected_track is original[1]
    client.scan()
    with pytest.raises(RuntimeError, match="Rescan"):
        client.preview(effect)
    client.token = secrets.token_hex(32)
    with pytest.raises(RuntimeError, match="pairing"):
        client.use(effect)


def test_paginated_catalog_and_ambiguous_plugins(paired):
    client, server = paired
    server.browser.sounds = folder(*(item(f"Keys {i}") for i in range(704)))
    other = item("Test Synth")
    other.uri = "other:Test Synth"
    server.browser.plugins = folder(item("Test Synth"), other)
    chunks = []
    rows = client.scan(chunks.append)
    assert len(chunks) >= 3
    assert sum(1 for r in rows if r["category"] == "Sounds") == 704
    preset = next(r for r in rows if r["name"] == "Bright")
    assert not preset["can_use"]
    with pytest.raises(RuntimeError, match="read only"):
        client.use(preset)


@pytest.mark.parametrize("bridge", [False, True])
def test_old_surfaces_are_read_only(monkeypatch, bridge):
    """Both legacy protocols, including other MIDI messages on the bridge."""
    calls = []
    with socket.socket() as listener:
        listener.bind((live.HOST, 0))
        listener.listen(1)
        listener.settimeout(3)
        port = listener.getsockname()[1]
        monkeypatch.setattr(live, "MCP", 0 if bridge else port)
        monkeypatch.setattr(live, "BRIDGE", port if bridge else 0)

        def receive():
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(2)
                while buf := conn.recv(4096):
                    data = json.loads(buf)
                    calls.append(data["type"])
                    if data["type"] == "get_session_info":
                        result = {"track_count": 1}
                    elif data["type"] == "get_track_info":
                        result = {
                            "is_midi_track": True,
                            "index": 0,
                            "name": "Keys",
                            "devices": [
                                {
                                    "name": "Grand",
                                    "type": "rack",
                                    "class_name": "InstrumentGroupDevice",
                                },
                                {"name": "Delay", "type": "audio_effect"},
                            ],
                        }
                    else:
                        path = data["params"]["path"]
                        result = {
                            "items": {
                                "plugins": [{"name": "VST3", "is_folder": True}],
                                "plugins/VST3": [
                                    {"name": "Synth A", "is_loadable": True}
                                ],
                                "sounds": [
                                    {
                                        "name": "Keys.adg",
                                        "is_loadable": True,
                                        "uri": "keys",
                                    }
                                ],
                                "instruments": [
                                    {
                                        "name": "Keys.adg",
                                        "is_loadable": True,
                                        "uri": "keys",
                                    }
                                ],
                            }[path]
                        }
                    if bridge:
                        packet = {"ok": True, "result": result, "id": data["id"]}
                        conn.sendall(
                            b'{"event":"note_on"}'
                            + b"\n"
                            + json.dumps(packet).encode()
                            + b"\n"
                        )
                    else:
                        packet = {"status": "success", "result": result}
                        conn.sendall(json.dumps(packet).encode())

        thread = threading.Thread(target=receive, daemon=True)
        thread.start()
        client = live.LiveClient()
        rows = client.scan()
        thread.join(timeout=1)
        assert {r["name"] for r in rows} == {"Grand", "Synth A", "Keys"}
        assert "read only" in client.status
        assert all(not r["can_preview"] and not r["can_use"] for r in rows)
        with pytest.raises(RuntimeError, match="read only"):
            client.use(rows[0])
        assert len(calls) == 6 and all(call.startswith("get_") for call in calls)


def test_scan_budget_never_triggers_actions():
    def read(cmd, **params):
        return {"track_count": 250}

    assert not live._fallback(read, list, time.monotonic() - 1)


def test_quest_replaces_only_the_named_instrument_without_adding_tracks(paired):
    client, server = paired
    song = server.song()
    target, other = song.tracks
    delay = target.devices[1]
    clip = SimpleNamespace(has_clip=True)
    target.clip_slots.append(clip)
    rows = client.scan()
    piano = next(r for r in rows if r["name"] == "Grand Piano")
    bass = next(r for r in rows if r["name"] == "Bass")
    assert piano["can_preview"] and piano["can_apply"]
    client.preview(piano)
    result = client.apply_to_track(piano, "Part 1")
    assert result == {"name": "Grand Piano", "track": "Part 1"}
    assert server.browser.audition is None
    assert song.view.selected_track is other
    assert song.tracks == [target, other] and target.name == "Part 1"
    assert target.devices[0].name == "Grand Piano" and target.devices[1] is delay
    assert target.clip_slots == [clip] and not other.devices
    client.apply_to_track(bass, "Part 1")
    assert target.devices[0].name == "Bass" and target.devices[1] is delay
    client.apply_to_track(piano, "Part 2")
    assert other.devices[0].name == "Grand Piano" and len(song.tracks) == 2


def test_quest_may_change_an_exposed_preset_only_on_its_original_device(paired):
    client, server = paired
    target, other = server.song().tracks
    other.devices = [device()]
    rows = client.scan()
    preset = next(
        r for r in rows if r["name"] == "Bright" and r["track"] == target.name
    )
    assert preset["can_apply"] and not preset["can_preview"]
    with pytest.raises(RuntimeError, match="this track"):
        client.apply_to_track(preset, other.name)
    client.apply_to_track(preset, target.name)
    assert target.devices[0].selected_preset_index == 1
    assert other.devices[0].selected_preset_index == 0
    target.devices[0].presets = []
    with pytest.raises(RuntimeError, match="list changed"):
        client.apply_to_track(preset, target.name)


def test_quest_denies_ambiguous_or_unsafe_targets(paired):
    client, server = paired
    song = server.song()
    rows = client.scan()
    by_name = {r["name"]: r for r in rows}
    piano = by_name["Grand Piano"]
    target, other = song.tracks
    original = list(target.devices)
    for row in [by_name["Filter"], next(r for r in rows if r["kind"] == "track")]:
        assert not row["can_apply"]
        with pytest.raises(RuntimeError, match="read only"):
            client.apply_to_track(row, target.name)
        with pytest.raises(RuntimeError, match="cannot perform"):
            client.apply_to_track(dict(row, can_apply=True), target.name)
    with pytest.raises(RuntimeError, match="unique"):
        client.apply_to_track(piano, "No such track")
    other.name = target.name
    with pytest.raises(RuntimeError, match="unique"):
        client.apply_to_track(piano, target.name)
    other.name = "Part 2"
    for obj, prop, message in [
        (target, "is_frozen", "Unfreeze"),
        (song, "is_playing", "Stop playback"),
        (song, "record_mode", "Stop playback"),
        (song, "session_record", "Stop playback"),
        (server.browser, "hotswap_target", "Hot-Swap"),
    ]:
        setattr(obj, prop, True)
        with pytest.raises(RuntimeError, match=message):
            client.apply_to_track(piano, target.name)
        setattr(obj, prop, None)
    assert target.devices == original and not other.devices
    target.devices[0].name = "Something else"
    with pytest.raises(RuntimeError, match="device changed"):
        client.apply_to_track(piano, target.name)
    client.scan()
    with pytest.raises(RuntimeError, match="Rescan"):
        client.apply_to_track(piano, target.name)


def test_quest_refuses_to_claim_a_failed_or_ignored_load(paired, monkeypatch):
    client, server = paired
    song = server.song()
    target, other = song.tracks
    piano = next(r for r in client.scan() if r["name"] == "Grand Piano")
    monkeypatch.setattr(server.browser, "load_item", lambda item: None)
    with pytest.raises(RuntimeError, match="did not confirm"):
        client.apply_to_track(piano, target.name)
    assert song.view.selected_track is other and len(song.tracks) == 2


def test_upgrade_only_replaces_an_unmodified_old_release(tmp_path, monkeypatch):
    monkeypatch.setattr(live_setup, "location_file", lambda: tmp_path / "path.txt")
    target = live_setup.install(tmp_path)
    before = live_setup.token_at(tmp_path)
    file = target / "__init__.py"
    old = b"known release\n"
    monkeypatch.setattr(live_setup, "_V030", hashlib.sha256(old).hexdigest())
    file.write_bytes(b"known release\r\n")
    live_setup.install(tmp_path)
    assert file.read_bytes() == REMOTE.read_bytes()
    assert before == live_setup.token_at(tmp_path)
    file.write_bytes(b"modified release")
    with pytest.raises(ValueError, match="different helper"):
        live_setup.install(tmp_path)
    assert file.read_bytes() == b"modified release"
    assert before == live_setup.token_at(tmp_path)
