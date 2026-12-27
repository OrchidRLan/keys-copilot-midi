"""Networking is mocked unless ROLAND_CATALOG_TEST=1 requests the live PDF."""

import hashlib
import io
import json
import os
from collections import Counter

import pytest

from keys_midi import roland
from keys_midi.routes import Route


def test_offline_starter_is_playable_on_channel_four(tmp_path, monkeypatch):
    monkeypatch.setattr(roland, "urlopen", lambda *_a, **_kw: pytest.fail("offline"))
    tones = roland.load_catalog(tmp_path)
    assert len(tones) == 6
    assert list(tmp_path.iterdir()) == []
    flute = next(row for row in tones if row["code"] == "PR284")
    route = Route(
        "hardware",
        "GO:KEYS",
        4,
        flute["program"],
        flute["bank_msb"],
        flute["bank_lsb"],
    )
    assert [msg.bytes() for msg in route.setup()] == [
        [0xB3, 0, 71],
        [0xB3, 32, 98],
        [0xC3, 27],
    ]


def test_rows_keep_distinct_codes_and_flag_only_shared_addresses():
    rows = roland._rows(
        [
            "Category No. ToneName MSB LSB PC",
            "Piano PR001 Test Name    71 96 1  ",
            "Piano PR001 Test Name 71 96 1",
            "Pad CM123 Test Name 87 85 128",
            "Drums CD001 Kit 86 65 1",
            "Pad CM004 Another Name 87 85 128",
        ]
    )
    assert [x["program"] for x in rows] == [0, 127, 127]
    assert [x["ambiguous"] for x in rows] == [False, True, True]
    with pytest.raises(ValueError, match="Conflicting"):
        roland._rows(["Piano PR001 X 71 96 1", "Piano PR001 Y 71 96 2"])


@pytest.mark.parametrize("numbers", ["71 98 0", "71 98 129", "128 98 12", "71 128 2"])
def test_invalid_midi_values(numbers):
    with pytest.raises(ValueError, match="Invalid"):
        roland._rows([f"Piano PR001 Tone {numbers}"])


def test_download_failure_does_not_replace_local_file(tmp_path, monkeypatch):
    def offline(url, timeout):
        assert timeout == 10 and url == roland.TONE_LIST
        raise TimeoutError()

    path = tmp_path / roland.CACHE_NAME
    path.write_bytes(b"corrupt")
    monkeypatch.setattr(roland, "urlopen", offline)
    with pytest.raises(ValueError, match="reach Roland"):
        roland.load_catalog(tmp_path, download=True)
    assert path.read_bytes() == b"corrupt"
    assert len(roland.load_catalog(tmp_path)) == 6

    data = io.BytesIO(b"x" * 2**21)
    monkeypatch.setattr(roland, "urlopen", lambda *_a, **_kw: data)
    with pytest.raises(ValueError, match="incomplete"):
        roland.load_catalog(tmp_path, download=True)
    assert path.read_bytes() == b"corrupt"


def test_cache_validation(tmp_path, monkeypatch):
    tones = roland.load_catalog(tmp_path)
    payload = json.dumps(tones, separators=(",", ":")).encode("ascii")
    monkeypatch.setattr(roland, "_CACHE_SHA256", hashlib.sha256(payload).hexdigest())
    monkeypatch.setattr(roland, "_download", lambda: tones)
    folder = tmp_path / "portable"
    assert roland.load_catalog(folder, download=True) == tones
    assert (folder / roland.CACHE_NAME).read_bytes() == payload
    monkeypatch.setattr(roland, "_download", lambda: pytest.fail("cached"))
    assert roland.load_catalog(folder, download=True) == tones


@pytest.mark.skipif(
    os.getenv("ROLAND_CATALOG_TEST") != "1", reason="opt-in Roland catalog download"
)
def test_official_pdf(tmp_path):
    tones = roland.load_catalog(tmp_path, download=True)
    assert len(tones) == len({t["name"] for t in tones}) == roland.TONE_COUNT
    assert Counter(t["code"][:2] for t in tones) == {"PR": 317, "CM": 837}
    assert {t["code"] for t in tones if t["ambiguous"]} == {
        "PR018",
        "PR019",
        "PR020",
        "PR023",
        "PR024",
        "PR025",
    }
    assert len({(t["bank_msb"], t["bank_lsb"], t["program"]) for t in tones}) == 1151
    assert roland.load_catalog(tmp_path) == tones
    assert all(t in tones for t in roland.load_catalog(tmp_path / "absent"))
