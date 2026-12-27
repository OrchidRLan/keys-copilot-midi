"""Exercise the XR worker without a headset, MIDI driver or paired Live session."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from keys_midi import quest
from keys_midi.portable import ROLAND, SETTINGS, SYNTH
from keys_midi.sounds import DAW, GO, WIN, live_sounds, target

GS = "Microsoft GS Wavetable Synth 0"
KEYS = "GO:KEYS 5 1"
GENERIC = "Roland Digital Piano 2"
SCOPE = {"document": "session-a", "track": "Lead"}
PLAY = {
    "op": "play",
    "id": "gm:73",
    "notes": [{"pitch": 60, "start_time": 0, "duration": 1}],
    "bpm": 120,
    **SCOPE,
}


@pytest.fixture
def service(tmp_path):
    midi = SimpleNamespace(get_output_names=Mock(return_value=[GS, KEYS]))
    output = Mock(spec=quest.QuestOutput)
    output.play.return_value = 0.5
    live = Mock(spec=quest.LiveClient)
    worker = quest.QuestSounds(tmp_path, midi, output, live, automatic=False)
    worker.live_rows = live_sounds(
        [
            {
                "id": "instrument",
                "name": "Soft Flute",
                "detail": "Flutes / Soft",
                "kind": "browser",
                "category": "Instruments",
                "can_apply": True,
                "can_preview": True,
            },
            {
                "id": "preset",
                "name": "Breeze",
                "category": "Plug-in",
                "track": "Lead",
                "kind": "preset",
                "can_apply": True,
                "can_preview": False,
            },
            {
                "id": "audition",
                "name": "Bell",
                "detail": "Bells",
                "kind": "browser",
                "category": "Sounds",
                "can_apply": False,
                "can_preview": True,
            },
        ]
    )
    return worker


def catalog(service, **kwargs):
    response = service.request({"op": "catalog", **SCOPE, **kwargs})
    return {row[0]: row[1:] for row in response["items"]}


def choose(service, op, key, **kwargs):
    return service.request({"op": op, "id": key, **SCOPE, **kwargs})


def test_catalog_searches_appended_sources_and_never_sends_notes(service):
    assert len(catalog(service)) == 128 + 6 + 3
    hits = catalog(service, query="ＦＬＵＴＥ")
    assert set(hits) == {"gm:73", "gm:75", "go:PR284", "live:instrument"}
    assert hits["gm:75"][1] == "Pan flute"
    assert hits["gm:73"] == [WIN, "Flute", "Pipes", True, True]
    assert hits["go:PR284"] == [GO, "Soloistic Flute", "PR284", True, True]
    assert hits["live:instrument"] == [DAW, "Soft Flute", "Instruments", True, True]
    assert set(catalog(service, query="roland pr284")) == {"go:PR284"}
    assert set(catalog(service, query="ableton breeze")) == {"live:preset"}
    assert not catalog(service, query="no such sound")
    assert not service.live.mock_calls and not service.output.mock_calls


def test_refresh_only_uses_paired_live_and_retries_failed_roland_download(
    service, monkeypatch
):
    # Execute both workers synchronously to pin the offline and online results.
    monkeypatch.setattr(
        quest, "Thread", lambda target, daemon: SimpleNamespace(start=target)
    )
    monkeypatch.setattr(quest.live_setup, "library", lambda: service.folder)
    monkeypatch.setattr(quest.live_setup, "token_at", lambda _: "paired")
    client = Mock(token="paired", status="Connected")
    client.scan.return_value = [service.live_rows[0].data, {"can_apply": False}]
    monkeypatch.setattr(quest, "LiveClient", lambda token: client)
    tones = [tone.data for tone in service.roland]
    extra = {**tones[0], "code": "PR007", "name": "Test tone"}
    fetch = Mock(side_effect=[OSError("offline"), [*tones, extra]])
    monkeypatch.setattr(quest, "load_catalog", fetch)
    service.automatic = True
    first = catalog(service, refresh=True)
    assert "go:PR001" in first and "go:PR007" not in first
    assert "live:instrument" in first
    assert "go:PR007" in catalog(service, refresh=True)
    assert client.scan.call_args_list == [call(paired_only=True)] * 2
    assert fetch.call_args_list == [call(service.folder, download=True)] * 2


def test_invalid_scope_is_rejected_before_any_midi_change(service):
    catalog(service)
    valid = {"op": "apply", "id": "gm:73", **SCOPE}
    for malformed in (
        {"document": ["session-a"]},
        {"document": []},
        {"document": False},
        {"document": 0},
        {"document": " "},
        {"document": "x" * 129},
        {"id": " "},
        {"id": "x" * 193},
        {"id": ["gm:73"]},
        {"track": "  "},
        {"track": "x" * 129},
    ):
        with pytest.raises(ValueError):
            service.request({**valid, **malformed})
    assert not service.output.mock_calls and not service.live.mock_calls


def test_hardware_disappearing_after_scan_blocks_preview_and_apply(service):
    assert catalog(service)["go:PR284"][-2:] == [True, True]
    service.midi.get_output_names.return_value = []
    for key in ("gm:73", "go:PR284"):
        for op in ("preview", "apply"):
            with pytest.raises(ValueError):
                choose(service, op, key)
        assert catalog(service)[key][-2:] == [False, False]
    assert not service.output.mock_calls


def test_duplicate_address_and_multiple_devices_cannot_auto_select(service):
    service.roland[0].data["ambiguous"] = True
    rows = catalog(service)
    assert rows["go:PR001"][-3:] == ["Address conflict", False, False]
    with pytest.raises(ValueError, match="conflict"):
        choose(service, "apply", "go:PR001")
    service.midi.get_output_names.return_value = [KEYS, "GO:KEYS 3 2"]
    assert catalog(service)["go:PR284"][-2:] == [False, False]
    with pytest.raises(ValueError):
        choose(service, "preview", "go:PR284")
    assert not service.output.mock_calls


def test_generic_roland_requires_confirmed_port_and_never_falls_back(service):
    service.midi.get_output_names.return_value = [GS, GENERIC]
    assert catalog(service)["go:PR284"][-2:] == [False, False]
    config = target(service.roland[0], [GENERIC], GENERIC)
    config.save(service.folder / SETTINGS)
    assert catalog(service)["go:PR284"][-2:] == [True, True]
    choose(service, "preview", "go:PR284")
    chosen = service.output.preview.call_args.args[0]
    assert (chosen.sound, chosen.output, chosen.channel) == (ROLAND, GENERIC, 4)
    assert (chosen.bank_msb, chosen.bank_lsb, chosen.program) == (71, 98, 27)
    assert not service.choices
    choose(service, "apply", "go:PR284")
    service.output.select.assert_called_once_with(chosen)
    # Another GO:KEYS is not the explicitly selected device.
    service.midi.get_output_names.return_value = [GS, KEYS]
    with pytest.raises(ValueError):
        service.request({**PLAY, "id": "go:PR284"})
    service.output.play.assert_not_called()


def test_live_presets_are_specific_to_the_existing_track(service):
    assert catalog(service)["live:preset"][-2:] == [True, False]
    assert "live:preset" not in catalog(service, track="Rhythm")
    with pytest.raises(ValueError):
        choose(service, "apply", "live:preset", track="Rhythm")
    with pytest.raises(ValueError):
        choose(service, "preview", "live:preset")
    assert not service.live.mock_calls
    result = choose(service, "apply", "live:preset")
    assert result["source"] == DAW and result["track"] == "Lead"
    service.live.apply_to_track.assert_called_once_with(
        service.live_rows[1].data, "Lead"
    )
    assert not service.choices


def test_source_switch_stops_live_preview_without_committing_auditions(service):
    assert catalog(service)["live:audition"][-2:] == [False, True]
    choose(service, "preview", "live:audition")
    with pytest.raises(ValueError):
        choose(service, "apply", "live:audition")
    choose(service, "preview", "gm:73")
    assert service.live.method_calls == [
        call.preview(service.live_rows[2].data),
        call.stop_preview(),
    ]
    assert service.output.preview.call_args.args[0].sound == SYNTH
    service.request({"op": "stop"})
    service.request({"op": "stop"})
    service.live.stop_preview.assert_called_once()
    assert not service.choices and service.playing is None


def test_play_requires_matching_document_track_and_selected_id(service):
    catalog(service)
    choose(service, "apply", PLAY["id"])
    reply = service.request(PLAY)
    assert reply["seconds"] == 0.5
    assert isinstance(reply["playback"], str) and reply["playback"]
    config = service.output.select.call_args.args[0]
    service.output.play.assert_called_once_with(config, PLAY["notes"], PLAY["bpm"])
    calls = list(service.output.mock_calls)
    for change in ({"document": "session-b"}, {"track": "Other"}, {"id": "gm:1"}):
        with pytest.raises(ValueError):
            service.request({**PLAY, **change})
    for op in ("preview", "apply"):
        with pytest.raises(ValueError):
            choose(service, op, "go:unknown")
    assert service.output.mock_calls == calls
    service.request({"op": "stop"})
    assert service.playing is None
    service.request({"op": "clear", **SCOPE})
    with pytest.raises(ValueError):
        service.request(PLAY)


def test_status_confirms_only_latest_run_on_its_own_track_and_document(service):
    catalog(service)
    choose(service, "apply", PLAY["id"])
    first = service.request(PLAY)["playback"]
    second = service.request(PLAY)["playback"]
    assert first != second
    inactive = {"playing": False, "completed": False}
    service.output.status.return_value = {"playing": True, "completed": False}
    assert choose(service, "status", first) == inactive
    assert choose(service, "status", second, document="session-b") == inactive
    assert choose(service, "status", second, track="Other") == inactive
    service.output.status.assert_not_called()
    assert choose(service, "status", second) == service.output.status.return_value
    service.output.status.return_value = {"playing": False, "completed": True}
    assert choose(service, "status", second) == service.output.status.return_value
    service.request({"op": "stop"})
    assert choose(service, "status", second) == inactive
    third = service.request(PLAY)["playback"]
    choose(service, "preview", "gm:73")
    assert choose(service, "status", third) == inactive


def test_only_successful_live_apply_clears_this_track_selection(service):
    catalog(service)
    choose(service, "apply", "gm:73")
    choose(service, "apply", "gm:73", track="Other")
    service.live.apply_to_track.side_effect = RuntimeError("Track changed")
    with pytest.raises(RuntimeError, match="Track changed"):
        choose(service, "apply", "live:instrument")
    assert service.request(PLAY)["seconds"] == 0.5
    service.live.apply_to_track.side_effect = None
    choose(service, "apply", "live:instrument")
    with pytest.raises(ValueError):
        service.request(PLAY)
    assert service.request({**PLAY, "track": "Other"})["seconds"] == 0.5


def test_stdio_returns_one_response_per_line_and_stops_on_eof(tmp_path):
    # Real pipes, injected devices. No network, pairing file or system MIDI access.
    worker = """
from pathlib import Path
import sys
from unittest.mock import Mock
from keys_midi import quest
midi = Mock()
midi.get_output_names.return_value = ["Microsoft GS Wavetable Synth 0"]
output = Mock()
service = quest.QuestSounds(Path(sys.argv[1]), midi, output, automatic=False)
quest.QuestSounds = lambda folder: service
quest.serve()
output.preview.assert_called_once()
assert output.method_calls[-1][0] == "stop"
"""
    commands = [
        b"not JSON",
        b"[]",
        json.dumps({"op": "catalog", "query": "windows flute"}).encode(),
        json.dumps({"op": "preview", "track": "Lead", "id": "gm:73"}).encode(),
    ]
    result = subprocess.run(
        [sys.executable, "-c", worker, str(tmp_path)],
        input=b"\n".join(commands) + b"\n",
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        timeout=15,
        check=True,
    )
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    assert [r["ok"] for r in replies] == [False, False, True, True]
    assert replies[2]["result"]["items"][0][0] == "gm:73"
    assert replies[3]["result"]["name"] == "Flute"
