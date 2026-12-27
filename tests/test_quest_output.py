from threading import Event
from types import SimpleNamespace

import pytest

from keys_midi.portable import LIVE, Setup
from keys_midi.quest_output import QuestOutput
from keys_midi.roland import load_catalog
from keys_midi.sounds import roland_sounds, target, windows_sounds

GS = "Microsoft GS Wavetable Synth 0"
GO = "GO:KEYS 5 2"


class Midi:
    """No input methods, so opening a keyboard fails the test."""

    def __init__(self):
        self.names = [GS, GO]
        self.opened = []
        self.closed = Event()
        self.closed.set()
        self.messages = []
        self.fail = None

    def get_output_names(self):
        return self.names

    def open_output(self, name):
        assert self.closed.is_set(), "Previous output still in use"
        self.closed.clear()
        self.opened.append(name)

        def send(msg):
            assert not self.closed.is_set()
            if msg.type == self.fail:
                raise OSError("Disconnected")
            self.messages.append(msg.bytes())

        return SimpleNamespace(send=send, close=self.closed.set)


def windows(program=40):
    return target(windows_sounds()[program], [GS])


def note(**kwargs):
    return {"pitch": 60, "duration": 1, "start_time": 0, **kwargs}


def test_preview_restores_same_destination_and_releases_it(tmp_path):
    midi = Midi()
    output = QuestOutput(midi)
    tones = roland_sounds(load_catalog(tmp_path))
    output.select(target(tones[0], midi.names, GO))
    assert midi.closed.is_set()
    output.select(windows())
    output.preview(target(tones[-1], midi.names, GO), seconds=0.025)
    assert midi.closed.wait(2)
    assert midi.opened == [GO, GS, GO]
    assert midi.messages == [
        [179, 0, 71],
        [179, 32, 96],
        [195, 0],
        [192, 40],
        [179, 0, 71],
        [179, 32, 98],
        [195, 27],
        [147, 60, 78],
        [131, 60, 0],
        [179, 0, 71],
        [179, 32, 96],
        [195, 0],
    ]


def test_canceled_preview_cannot_stop_its_successor():
    midi = Midi()
    output = QuestOutput(midi)
    output.preview(windows(), 0.05)
    output.preview(windows(0), 3)
    try:
        assert not midi.closed.wait(0.1)
    finally:
        output.stop()
        output.stop()
    assert midi.closed.is_set()
    assert midi.messages == [
        [192, 40],
        [144, 60, 78],
        [128, 60, 0],
        [192, 0],
        [144, 60, 78],
        [128, 60, 0],
    ]


def test_timed_playback_merges_duplicate_pitches_and_releases_before_new_attack():
    midi = Midi()
    output = QuestOutput(midi)
    notes = [
        note(duration=0.1),
        note(duration=0.05),
        note(start_time=0.1, duration=0.05, velocity=51),
        note(mute=True),
        note(velocity=0),
    ]
    assert output.play(windows(), notes, bpm=120) == pytest.approx(0.075)
    assert midi.closed.wait(2)
    assert midi.messages == [
        [192, 40],
        [144, 60, 100],
        [128, 60, 0],
        [144, 60, 51],
        [128, 60, 0],
    ]


def test_stop_has_no_global_reset_and_never_releases_unplayed_notes():
    midi = Midi()
    output = QuestOutput(midi)
    assert (
        output.play(windows(), [note(duration=120), note(start_time=7, pitch=42)], 60)
        == 120
    )
    output.stop()
    assert midi.messages == [[192, 40], [144, 60, 100], [128, 60, 0]]
    assert midi.closed.is_set()


def test_rounding_error_does_not_swallow_repeat_at_a_beat_boundary():
    midi = Midi()
    output = QuestOutput(midi)
    notes = [
        note(start_time=0.1, duration=0.2),
        note(start_time=0.3, duration=0.1),
    ]
    output.play(windows(), notes, 120)
    assert midi.closed.wait(2)
    assert midi.messages.count([144, 60, 100]) == 2


def test_completion_requires_successful_natural_end_and_connected_output():
    midi = Midi()
    output = QuestOutput(midi)
    inactive = {"completed": False, "playing": False}
    assert output.status() == inactive
    output.play(windows(), [note(duration=10)], 60)
    assert output.status() == {"completed": False, "playing": True}
    output.stop()
    assert output.status() == inactive
    output.play(windows(), [note(duration=0.03)], 60)
    assert midi.closed.wait(2)
    assert output.status() == {"completed": True, "playing": False}
    midi.names = []
    assert output.status() == inactive
    midi.names = [GS]
    assert output.status() == inactive


def test_output_loss_during_clip_cannot_turn_into_success_on_reconnect():
    midi = Midi()
    output = QuestOutput(midi)
    output.play(windows(), [note(duration=10)], 60)
    midi.names = []
    assert output.status() == {"playing": False, "completed": False}
    assert midi.closed.is_set()
    midi.names = [GS]
    assert output.status() == {"playing": False, "completed": False}


def test_final_note_off_failure_does_not_count_as_a_finished_clip():
    midi = Midi()
    output = QuestOutput(midi)
    midi.fail = "note_off"
    output.play(windows(), [note(duration=0.03)], 60)
    assert midi.closed.wait(2)
    assert output.status() == {"playing": False, "completed": False}
    assert output.error


def test_synchronous_note_failure_restores_last_program_and_closes():
    midi = Midi()
    output = QuestOutput(midi)
    output.select(windows(40))
    midi.fail = "note_on"
    with pytest.raises(OSError, match="Disconnected"):
        output.preview(windows(2))
    assert midi.closed.is_set()
    assert midi.messages == [[192, 40], [192, 2], [192, 40]]


def test_async_disconnect_cannot_leak_port_or_stale_error():
    midi = Midi()
    output = QuestOutput(midi)
    midi.fail = "note_off"
    output.preview(windows(), 0.02)
    assert midi.closed.wait(2)
    assert output.error == "Disconnected"
    midi.fail = None
    output.select(windows(1))
    assert output.error is None
    assert midi.closed.is_set()


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [note()] * 4097,
        [note(mute=True)],
        [note(), {}],
        [note(pitch=True)],
        [note(duration=0)],
        [note(start_time=float("nan"))],
        [note(start_time=-1)],
        [note(start_time=120)],
        [note(velocity=128)],
        [note(mute="false")],
    ],
)
def test_invalid_input_is_rejected_before_sending_anything(rows):
    midi = Midi()
    with pytest.raises(ValueError):
        QuestOutput(midi).play(windows(), rows, 60)
    assert not midi.opened


def test_no_fallback_device_and_only_approved_destinations():
    midi = Midi()
    output = QuestOutput(midi)
    for config in [Setup(), Setup(sound=LIVE, output="Bus 0")]:
        with pytest.raises(ValueError):
            output.preview(config)
    for names in [[GO], [GS, GS]]:
        midi.names = names
        with pytest.raises(ValueError):
            output.select(windows())
    for invalid in [0, float("nan"), float("inf"), False]:
        with pytest.raises(ValueError):
            output.play(windows(), [note()], invalid)
        with pytest.raises(ValueError):
            output.preview(windows(), invalid)
    assert not midi.opened
