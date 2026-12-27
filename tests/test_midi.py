import itertools
import json
import socket
import threading
from pathlib import Path
from urllib.request import urlopen

import mido
import pytest

from keys_midi.engine import Engine
from keys_midi.inputs import _listen, learn
from keys_midi.layout import Layout
from keys_midi.routes import Route, match_port
from keys_midi.server import monitor

ROOT = Path(__file__).resolve().parents[1]
ROUTES = {
    "keys": {
        "kind": "hardware",
        "port": "Module",
        "channel": 3,
        "bank_msb": 1,
        "bank_lsb": 2,
        "program": 0,
    },
    "flute": {"kind": "live", "port": "Virtual", "channel": 4},
}


class Port:
    def __init__(self):
        self.sent = []
        self.closed = False

    def send(self, msg):
        assert not self.closed
        self.sent.append(msg.bytes())

    def close(self):
        self.closed = True


class Backend:
    def __init__(self):
        self.ports = {}

    def get_output_names(self):
        return ["Module", "Virtual"]

    def open_output(self, name):
        self.ports[name] = Port()
        return self.ports[name]


def test_geometry_all_contiguous_midi_ranges():
    for start in range(128):
        for count in range(1, 129 - start):
            keys = Layout(start, count, 1000).keys()
            assert len(keys) == count
            assert keys[0]["center_mm"] - keys[0]["width_mm"] / 2 == pytest.approx(
                0, abs=1e-5
            )
            assert keys[-1]["center_mm"] + keys[-1]["width_mm"] / 2 == pytest.approx(
                1000
            )
            assert all(
                a["center_mm"] < b["center_mm"] for a, b in itertools.pairwise(keys)
            )


@pytest.mark.parametrize(
    "start,count,white",
    [
        (48, 25, 15),
        (36, 37, 22),
        (36, 49, 29),
        (36, 61, 36),
        (24, 73, 43),
        (28, 76, 45),
        (21, 88, 52),
    ],
)
def test_common_sizes(start, count, white):
    keys = Layout(start, count).keys()
    assert sum(not k["black"] for k in keys) == white
    assert next(k for k in keys if k["note"] == 60)["name"] == "C4"


def test_examples():
    for path in (ROOT / "examples").glob("*.json"):
        profile = json.loads(path.read_text())
        Engine(Layout(**profile["layout"]), profile["routes"])


@pytest.mark.parametrize(
    "args", [(21, 108), (-1, 10), (60, 0), (24, 73, float("nan")), (True, 50)]
)
def test_bad_layout(args):
    with pytest.raises(ValueError):
        Layout(*args)


def test_learning_and_port_selection():
    port = Port()
    port.iter_pending = lambda: iter(
        [
            mido.Message("note_on", note=36, velocity=0),
            mido.Message("note_on", note=21),
            mido.Message("note_on", note=108),
        ]
    )
    assert learn(port, 1222)["count"] == 88
    assert match_port("stage", ["Stage", "Other"]) == "Stage"
    assert match_port("Stage", ["Stage", "Stage 2"]) == "Stage"
    with pytest.raises(ValueError):
        match_port("sta", ["Stage", "Stage 2"])


def test_velocity_timing_filter_and_zero_velocity_release():
    now = [1.0]
    e = Engine(channel=2, clock=lambda: now[0])
    e.receive(mido.Message("note_on", note=60))
    assert not e.state()["held"]
    e.receive(mido.Message("note_on", note=21, channel=1, velocity=127))
    now[0] += 0.75
    assert e.state()["held"][0]["duration_ms"] == 750
    e.receive(mido.Message("note_on", note=21, channel=1, velocity=0))
    assert not e.state()["held"]
    n = e.state()["recent"][0]
    assert not n["visible"] and n["velocity"] == 127 and n["channel"] == 2


def test_bank_program_and_route_cleanup():
    backend = Backend()
    e = Engine(routes=ROUTES, midi=backend)
    e.select("keys")
    a = backend.ports["Module"]
    assert a.sent == [[178, 0, 1], [178, 32, 2], [194, 0]]
    e.receive(mido.Message("note_on", note=60, velocity=110))
    e.receive(mido.Message("control_change", control=64, value=127))
    e.select("flute")
    b = backend.ports["Virtual"]
    assert a.closed and a.sent[-2:] == [[178, 64, 0], [130, 60, 64]]
    e.receive(mido.Message("note_off", note=60))
    assert b.sent == [[179, 64, 127]]
    e.receive(mido.Message("note_on", note=63, velocity=77))
    assert b.sent[-1] == [147, 63, 77]
    e.reset()
    assert b.closed and b.sent[-2:] == [[179, 64, 0], [131, 63, 64]]
    assert e.state()["sound"] == "monitor" and not e.state()["sustain"]


def test_retrigger_and_channel_collision():
    backend = Backend()
    e = Engine(routes=ROUTES, midi=backend)
    e.select("flute")
    for ch in (0, 0, 1):
        e.receive(mido.Message("note_on", note=60, channel=ch))
    e.receive(mido.Message("note_off", note=60, channel=0))
    e.receive(mido.Message("control_change", control=123, channel=1))
    assert not e.state()["held"]
    assert [row[0] for row in backend.ports["Virtual"].sent if row[0] != 179] == [
        147,
        131,
    ] * 3


def test_bad_route_does_not_change_current_output():
    backend = Backend()
    e = Engine(routes=ROUTES, midi=backend)
    e.select("flute")
    for name in ["missing", "keys"]:
        backend.get_output_names = lambda: ["Virtual"]
        with pytest.raises(ValueError):
            e.select(name)
        assert e.state()["sound"] == "flute"
    with pytest.raises(ValueError):
        Route("live", "Virtual", 1, program=3)
    with pytest.raises(ValueError):
        Route("hardware", "Keys", 17)


def test_bridge_fragmentation_and_http_snapshot():
    e = Engine()
    client, peer = socket.socketpair()
    with client, peer:
        peer.sendall(
            b'{"event":"transport"}\n{"event":"note_on","pitch":60,"velocity":90}\n'
        )
        peer.sendall(b'{"event":"cc","control":64,"value":127}\n')
        peer.shutdown(socket.SHUT_WR)
        with pytest.raises(ConnectionError):
            _listen(client, threading.Event(), e)
    with monitor(e, 0) as http:
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        try:
            url = f"http://127.0.0.1:{http.server_port}"
            with urlopen(url + "/state", timeout=3) as r:
                state = json.load(r)
            assert state["sustain"] and state["held"][0]["name"] == "C4"
            with urlopen(url + "/layout", timeout=3) as r:
                assert len(json.load(r)) == 61
        finally:
            http.shutdown()
            worker.join()
