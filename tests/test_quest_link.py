"""Run a local subprocess with simulated audio, never a MIDI output or Live."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from quest.quest_link import QuestLink

_WORKER = """
import json, sys, os, time
from pathlib import Path

assert sys.argv[1:] == ["quest"]
log = Path(__file__).with_suffix(".log")
for line in sys.stdin.buffer:
    packet = json.loads(line)
    with log.open("a") as f:
        print(json.dumps(packet), file=f)
    if packet.get("id") == "hang":
        time.sleep(20)
    if packet.get("id") == "malformed":
        print("bad data", flush=True)
        continue
    if packet.get("id") == "denied":
        print(json.dumps({"ok":False,"error":"Not installed."}), flush=True)
        continue
    if packet["op"] == "catalog":
        sys.stderr.write("warning" * 300000)
        packet["library"] = "x" * 1500000
    packet["pid"] = os.getpid()
    print(json.dumps({"ok":True,"result":packet}), flush=True)
print("closed", file=log.open("a"))
"""


@pytest.fixture
def link(tmp_path, monkeypatch):
    worker = tmp_path / "worker test.py"
    worker.write_text(_WORKER, encoding="utf8")
    spawn = subprocess.Popen

    def fake(args, **kwargs):
        assert args == [str(Path(sys.executable).resolve()), "quest"]
        assert kwargs["stderr"] == subprocess.DEVNULL
        return spawn([sys.executable, str(worker), "quest"], **kwargs)

    monkeypatch.setattr("quest.quest_link.subprocess.Popen", fake)
    host = QuestLink(sys.executable)
    try:
        yield host, worker.with_suffix(".log")
    finally:
        host.close()


def test_one_child_serializes_requests_and_closes_on_eof(link):
    host, log = link
    response = host.request({"op": "catalog", "query": "flute", "refresh": True})
    assert len(response["library"]) == 1500000
    assert response["query"] == "flute" and response["refresh"] is True

    def preview(i):
        return host.request({"op": "preview", "track": "笛子", "id": f"gm:{i}"})

    with ThreadPoolExecutor(max_workers=5) as pool:
        replies = list(pool.map(preview, range(18)))
    assert [r["id"] for r in replies] == [f"gm:{i}" for i in range(18)]
    assert {r["pid"] for r in replies} == {response["pid"]}
    assert all(r["track"] == "笛子" for r in replies)
    host.stop()
    host.close()
    assert log.read_text().splitlines()[-1] == "closed"
    with pytest.raises(RuntimeError, match="closed"):
        preview(1)


def test_only_host_can_supply_document_notes_and_bpm(link):
    host, _ = link
    packet = {
        "op": "play",
        "id": "gm:73",
        "track": "Part",
        "document": "injected",
        "bpm": 22,
        "notes": [{"pitch": 3}],
        "executable": "not used",
        "clip_index": 22,
    }
    notes = [{"pitch": 60}]
    result = host.request(packet, document="doc", notes=notes, bpm=88)
    result.pop("pid")
    assert result == {
        "op": "play",
        "id": "gm:73",
        "track": "Part",
        "document": "doc",
        "bpm": 88,
        "notes": notes,
    }
    with pytest.raises(ValueError):
        host.request(packet)
    with pytest.raises(ValueError):
        host.request(packet, document="doc")
    with pytest.raises(ValueError):
        host.request(dict(packet, op="apply"))
    assert host.request(dict(packet, op="clear"), document="doc")["document"] == "doc"


def test_status_does_not_launch_a_missing_worker_and_uses_only_host_document(link):
    host, log = link
    packet = {"op": "status", "track": "Part", "id": "run", "document": "forged"}
    with pytest.raises(ValueError):
        host.request(packet)
    assert host.request(packet, document="doc") == {
        "playing": False,
        "completed": False,
    }
    assert not log.exists()
    host.request({"op": "preview", "track": "Part", "id": "gm:73"})
    result = host.request(packet, document="doc")
    result.pop("pid")
    assert result == {**packet, "document": "doc"}


@pytest.mark.parametrize("key", ["hang", "malformed"])
def test_uncertain_operation_is_not_replayed(link, key):
    host, log = link
    initial = host.request({"op": "preview", "track": "Part", "id": "ok"})
    host.timeout = 0.4
    with pytest.raises(RuntimeError, match="Check the track"):
        host.request({"op": "apply", "track": "Part", "id": key}, document="doc")
    host.timeout = 5
    again = host.request({"op": "preview", "track": "Part", "id": "second"})
    assert again["pid"] != initial["pid"]
    assert [json.loads(line)["op"] for line in log.read_text().splitlines()] == [
        "preview",
        "apply",
        "preview",
    ]


def test_worker_rejection_keeps_session_alive(link):
    host, _ = link
    first = host.request({"op": "preview", "track": "Part", "id": "ok"})
    with pytest.raises(RuntimeError, match="Not installed"):
        host.request({"op": "preview", "track": "Part", "id": "denied"})
    assert host.request({"op": "stop"})["pid"] == first["pid"]


def test_stop_and_malformed_requests_never_spawn(tmp_path):
    host = QuestLink(tmp_path / "missing.exe")
    host.stop()
    for command in [
        None,
        {},
        {"op": "launch"},
        {"op": "catalog", "query": "x" * 65},
        {"op": "preview", "track": " "},
        {"op": "preview", "track": "P", "id": []},
        {"op": "preview", "track": "x" * 129, "id": "1"},
    ]:
        with pytest.raises(ValueError):
            host.request(command)
    with pytest.raises(RuntimeError, match="Install"):
        host.request({"op": "catalog"})
    host.close()
