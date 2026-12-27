from mido import Message

from keys_midi.check import assess
from keys_midi.layout import Layout


def test_sweep_separates_optional_features_and_ignores_other_channels():
    events = [Message("note_on", channel=1, note=30)]
    for n in (60, 61, 62):
        events += [
            Message("note_on", note=n, velocity=n),
            Message("note_on", note=n, velocity=0),
        ]
    result = assess(events, Layout(60, 3), 1)
    assert result["full_key_sweep"]
    assert result["velocity_range"] == [60, 62]
    assert not result["sustain_down_and_up"]
    assert not assess(events, Layout(60, 3))["full_key_sweep"]


def test_sweep_requires_releases():
    result = assess([Message("note_on", note=60)], Layout(60, 1))
    assert not result["full_key_sweep"]
    assert result["missing_keys"] == ["C4"] and result["held_at_end"] == [60]
