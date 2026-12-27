from types import SimpleNamespace

import mido
import pytest

from keys_midi.layout import Layout
from keys_midi.portable import EXTERNAL, LIVE, LOCAL, SYNTH, Session, Setup, resolve

GS = "Microsoft GS Wavetable Synth 0"


class Midi:
    def __init__(self):
        self.inputs = ["Piano 0"]
        self.outputs = [GS]
        self.sent = []
        self.opened = []
        self.busy = False

    def get_output_names(self):
        return self.outputs

    def get_input_names(self):
        return self.inputs

    def open_input(self, name, callback):
        if self.busy:
            raise OSError("busy")
        self.opened.append(name)
        self.play = callback
        return SimpleNamespace(close=lambda: self.opened.remove(name))

    def open_output(self, name):
        assert name in self.outputs
        self.opened.append(name)
        return SimpleNamespace(
            close=lambda: self.opened.remove(name), send=self.sent.append
        )


@pytest.mark.parametrize(
    "setup",
    [
        Setup("钢琴 0", Layout(21, 88), SYNTH, GS, 1, 73),
        Setup("Keys", sound=LIVE, output="Bus 1", channel=8),
        Setup("Keys", sound=EXTERNAL, output="Keys", program=127),
        Setup(auto_input=False),
    ],
)
def test_remember_preferences(tmp_path, setup):
    path = tmp_path / "setup.json"
    Setup().save(path)
    setup.save(path)
    assert Setup.load(path) == setup
    assert list(tmp_path.iterdir()) == [path]


def test_port_resolution():
    assert resolve("Piano 0", ["Piano 1", "Piano 2"]) is None
    assert resolve("Piano 0", ["Piano 0", "Piano 0"]) is None
    assert resolve("Piano 0", ["Piano Pro 0"]) is None
    assert resolve("Piano 0", ["Piano 2"]) == "Piano 2"
    with pytest.raises(ValueError, match="feedback"):
        Setup("Bus 0", sound=LIVE, output="Bus 1")


def test_busy_unplug_and_reconnect():
    midi = Midi()
    session = Session(midi)
    setup = Setup("Piano 0", sound=SYNTH, output=GS, program=73)
    midi.busy = True
    session.apply(setup, midi.inputs, midi.outputs)
    assert session.issue and not midi.opened
    midi.busy = False
    for _ in range(2):
        session.apply(setup, midi.inputs, midi.outputs)
    assert [m.program for m in midi.sent] == [73]
    midi.play(mido.Message("note_on", note=61))
    session.apply(setup, ["Unrelated 0"], midi.outputs)
    assert not midi.opened and session.issue
    assert midi.sent[-1].type == "note_off"
    assert not session.engine.state()["held"]
    session.apply(setup, ["Piano 2"], [])
    assert session.issue and midi.opened == ["Piano 2"]
    session.apply(setup, ["Piano 2"], midi.outputs)
    assert not session.issue and midi.opened == ["Piano 2", GS]
    assert midi.sent[-1].program == 73
    session.close()
    assert not midi.opened


def test_learning_does_not_play_notes():
    midi = Midi()
    session = Session(midi)
    session.apply(Setup("Piano 0", sound=LOCAL), midi.inputs, midi.outputs)
    session.learn()
    for n in (21, 108):
        midi.play(mido.Message("note_on", note=n))
    assert session.learned == Layout(21, 88)
    assert not session.engine.state()["held"] and not midi.sent
    session.close()


@pytest.fixture(scope="module")
def tk_root():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        if "display" in str(exc).lower():
            pytest.skip(str(exc))
        raise
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def desktop(tmp_path, tk_root):
    import tkinter as tk

    from keys_midi.desktop import Desktop

    windows = []

    def start(midi):
        root = tk.Toplevel(tk_root)
        root.withdraw()
        app = Desktop(root, tmp_path / "setup.json", midi)
        windows.append(app)
        return app

    yield start
    for app in windows:
        app.exit()


def test_auto_select_and_restore(desktop):
    midi = Midi()
    app = desktop(midi)
    assert app.device.get() == "Piano 0" and app.sound.get() == SYNTH
    assert not midi.sent
    app.patch.set("Flute")
    app.save()
    assert not app.dirty and midi.sent[-1].program == 73
    app.session.close()
    midi.inputs = ["Other 1", "Piano 2"]
    restored = desktop(midi)
    assert restored.device.get() == "Piano 2"
    assert midi.opened == ["Piano 2", GS] and restored.patch.get() == "Flute"


def test_multiple_inputs_and_explicit_screen(desktop):
    from keys_midi.desktop import SCREEN

    midi = Midi()
    midi.inputs.append("Other 1")
    app = desktop(midi)
    app.save()
    assert not app.saved and not midi.opened
    app.device.set(SCREEN)
    app.change_input(None)
    app.save()
    app.session.close()
    midi.inputs.pop()
    restored = desktop(midi)
    assert restored.device.get() == SCREEN and midi.opened == [GS]


def test_first_keyboard_after_screen_preview(desktop):
    midi = Midi()
    midi.inputs = []
    app = desktop(midi)
    app.save()
    assert app.saved.device is None and midi.opened == [GS]
    midi.inputs = ["Piano 0"]
    app.scan(True)
    assert midi.opened == ["Piano 0", GS]
    assert Setup.load(app.path).device == "Piano 0"


def test_live_needs_a_port_and_remembers_channel(desktop):
    midi = Midi()
    app = desktop(midi)
    app.sound.set(LIVE)
    app.change_source(None)
    app.save()
    assert app.problem and not app.path.exists()
    midi.outputs.append("Virtual 2")
    app.scan(True)
    assert not app.port.get()
    app.port.set("Virtual 2")
    app.channel.set("4")
    app.save()
    assert Setup.load(app.path).channel == 4
    midi.play(mido.Message("note_on", note=60))
    assert midi.sent[-1].channel == 3
    app.session.close()
    restored = desktop(midi)
    assert restored.channel.get() == "4" and restored.port.get() == "Virtual 2"


def test_invalid_preferences_and_missing_synth(desktop):
    midi = Midi()
    midi.outputs = []
    app = desktop(midi)
    assert app.sound.get() == LOCAL
    app.session.close()
    app.path.write_text("{broken")
    recovered = desktop(midi)
    assert recovered.problem and recovered.dirty
    recovered.save()
    assert Setup.load(app.path).sound == LOCAL


def test_many_ports_are_listed_without_auto_routing(desktop):
    midi = Midi()
    midi.inputs = [f"Keyboard {i}" for i in range(128)]
    midi.outputs = [GS, *(f"Module {i}" for i in range(128))]
    app = desktop(midi)
    assert app.counts["text"] == "128 inputs  ·  129 outputs"
    assert list(app.device["values"])[1:-1] == midi.inputs
    app.sound.set(EXTERNAL)
    app.change_source(None)
    assert list(app.port["values"]) == midi.outputs[1:]
    assert not midi.opened
    app.device.set(midi.inputs[-1])
    app.change_input(None)
    app.port.set(midi.outputs[-1])
    app.save()
    assert midi.opened == [midi.inputs[-1], midi.outputs[-1]]


def test_all_general_midi_programs_and_family_restore(desktop):
    from keys_midi.portable import FAMILIES, PATCHES, QUICK

    midi = Midi()
    app = desktop(midi)
    assert len(FAMILIES) == 17 and len(PATCHES) == 128
    for family, items in FAMILIES.items():
        assert len(items) == 8
        if family == QUICK:
            continue
        app.family.set(family)
        app.change_family(None)
        for name in items:
            app.patch.set(name)
            assert app.read_setup().program == PATCHES[name]
    assert list(PATCHES.values()) == list(range(128))
    app.save()
    assert midi.sent[-1].program == 127
    app.session.close()
    restored = desktop(midi)
    assert restored.family.get() == "Sound effects"
    assert restored.patch.get() == app.patch.get()
