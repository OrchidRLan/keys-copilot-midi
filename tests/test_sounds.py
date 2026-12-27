from types import SimpleNamespace

import pytest

from keys_midi import live_setup
from keys_midi.portable import LIVE, ROLAND, SYNTH, Session, Setup
from keys_midi.roland import load_catalog
from keys_midi.sounds import (
    DAW,
    GO,
    WIN,
    Audition,
    Sound,
    go_port,
    roland_sounds,
    search,
    target,
    windows_sounds,
)

GS = "Microsoft GS Wavetable Synth 0"
PIANO = "Roland Digital Piano 1"


class Backend:
    def __init__(self):
        self.sent = []
        self.active = set()
        self.offline = False

    def get_input_names(self):
        return ["Input 0"]

    def get_output_names(self):
        return [GS, PIANO, "Bus 3"]

    def open_input(self, name, callback):
        self.active.add(name)
        return SimpleNamespace(close=lambda: self.active.remove(name))

    def open_output(self, name):
        assert name not in self.active
        if name == PIANO and self.offline:
            raise OSError("Disconnected")
        self.active.add(name)
        return SimpleNamespace(
            close=lambda: self.active.remove(name),
            send=lambda msg: self.sent.append((name, msg.bytes())),
        )


def test_search_by_source_and_partial_name(tmp_path):
    sounds = (
        windows_sounds()
        + roland_sounds(load_catalog(tmp_path))
        + [Sound(DAW, "Concert Flute", "Track 1")]
    )
    assert {s.source for s in search(sounds, "flUtE")} == {GO, WIN, DAW}
    assert [s.name for s in search(sounds, "ROLAND PR284")] == ["Soloistic Flute"]
    assert [s.name for s in search(sounds, "ＦＬＵＴＥ", DAW)] == ["Concert Flute"]
    assert search(sounds, "flute")[0].name == "Flute"
    assert not search(sounds, "not here")
    assert not go_port([PIANO])
    assert go_port(["GO:KEYS 5 1", PIANO]) == "GO:KEYS 5 1"


def test_roland_route_and_restore(tmp_path):
    midi = Backend()
    session = Session(midi)
    initial = Setup("Input 0", sound=SYNTH, output=GS, program=40)
    session.apply(initial, midi.get_input_names(), midi.get_output_names())
    player = Audition(session)
    tone = search(roland_sounds(load_catalog(tmp_path)), "PR284")[0]
    cfg = target(tone, midi.get_output_names(), PIANO)
    assert cfg.sound == ROLAND
    cfg.save(tmp_path / "p.json")
    assert cfg == Setup.load(tmp_path / "p.json")
    player.start(cfg)
    player.stop()
    player.stop()
    msgs = [data for port, data in midi.sent if port == PIANO]
    assert msgs[:5] == [
        [179, 0, 71],
        [179, 32, 98],
        [195, 27],
        [147, 60, 78],
        [131, 60, 0],
    ]
    assert session.active[0] == initial and midi.active == {"Input 0", GS}
    assert midi.sent[-1] == (GS, [192, 40])
    midi.offline = True
    with pytest.raises(ValueError, match="Disconnected"):
        player.start(cfg)
    assert session.active[0] == initial and not player.playing
    assert midi.active == {"Input 0", GS}
    session.close()
    assert not midi.active


def test_route_guards(tmp_path):
    backend = Backend()
    outputs = backend.get_output_names()
    r = roland_sounds(load_catalog(tmp_path))[0]
    with pytest.raises(ValueError):
        target(r, outputs, "Gone")
    r.data["ambiguous"] = True
    with pytest.raises(ValueError, match="address"):
        target(r, outputs, PIANO)
    track = Sound(DAW, "Test", "Track", {"kind": "track"})
    with pytest.raises(ValueError, match="channel"):
        target(track, outputs, "Bus 3")
    cfg = target(track, outputs, "Bus 3", 7)
    assert cfg.sound == LIVE and cfg.sound_name == "Test" and cfg.channel == 7
    with pytest.raises(ValueError):
        target(Sound(DAW, "x", "", {"kind": "browser"}), outputs, "Bus 3", 7)


def test_install_never_overwrites_another_script(tmp_path, monkeypatch):
    config = tmp_path / "path.txt"
    monkeypatch.setattr(live_setup, "location_file", lambda: config)
    lib = tmp_path / "User Library"
    lib.mkdir()
    path = live_setup.install(lib)
    assert live_setup.library() == lib
    key = live_setup.token_at(lib)
    assert len(key) == 64
    assert live_setup.install(lib) == path and key == live_setup.token_at(lib)
    script = path / "__init__.py"
    script.write_text("another version")
    with pytest.raises(ValueError):
        live_setup.install(lib)
    assert script.read_text() == "another version"


def test_browser_search_preview_and_save(tmp_path, monkeypatch):
    tk = pytest.importorskip("tkinter")
    from keys_midi.browser import Browser
    from keys_midi.desktop import Desktop

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        if "display" in str(exc).lower():
            pytest.skip(str(exc))
        raise
    root.withdraw()
    midi = Backend()
    app = Desktop(root, tmp_path / "config.json", midi)
    browser = app.browser = Browser(app, automatic=False)
    monkeypatch.setattr(browser, "scan_live", lambda: None)
    monkeypatch.setattr(browser, "load_roland", lambda: None)
    try:
        browser.open()
        browser.query.set("flute")
        assert {x.source for x in browser.shown} == {WIN, GO}
        browser.preview()
        assert app.audition.playing
        browser.query.set("not found")
        assert not app.audition.playing
        browser.query.set("PR284")
        assert str(browser.preview_btn["state"]) == "disabled"
        browser.port.set(PIANO)
        browser.remember_port(None)
        monkeypatch.setattr(
            "tkinter.messagebox.askyesno", lambda *_args, **_kwargs: False
        )
        browser.use()
        assert not app.path.exists()
        monkeypatch.setattr(
            "tkinter.messagebox.askyesno", lambda *_args, **_kwargs: True
        )
        browser.use()
        assert browser.window is None
        assert app.read_setup() == Setup.load(app.path)
        assert app.saved.bank_lsb == 98 and app.saved.sound_name == "Soloistic Flute"
        app.browse()
        browser.source.set(WIN)
        browser.query.set("violin")
        browser.use()
        assert app.saved.program == 40 and app.saved.bank_msb is None
    finally:
        app.exit()
