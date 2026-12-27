"""A local compatibility report. No device identifiers or performances are uploaded."""

import time

from .layout import label


def assess(messages, layout, channel=None):
    presses, releases, velocities, pedals, down = set(), set(), set(), set(), set()
    channels = set()
    for msg in messages:
        if msg.type not in ("note_on", "note_off", "control_change"):
            continue
        if channel is not None and msg.channel + 1 != channel:
            continue
        channels.add(msg.channel + 1)
        if msg.type == "control_change":
            if msg.control == 64:
                pedals.add(msg.value >= 64)
            continue
        key = msg.channel, msg.note
        if msg.type == "note_on" and msg.velocity:
            presses.add(msg.note)
            velocities.add(msg.velocity)
            down.add(key)
        elif key in down:
            releases.add(msg.note)
            down.remove(key)
    expected = set(range(layout.lowest, layout.lowest + layout.count))
    return {
        "observed_channels": sorted(channels),
        "expected_keys": len(expected),
        "keys_pressed_and_released": len(expected & releases),
        "missing_keys": [label(k) for k in sorted(expected - releases)],
        "outside_range": sorted(presses - expected),
        "held_at_end": sorted({n for _, n in down}),
        "velocity_range": [min(velocities), max(velocities)] if velocities else None,
        "sustain_down_and_up": len(pedals) == 2,
        "full_key_sweep": expected == releases == presses and not down,
    }


def sample(port, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        yield from port.iter_pending()
        time.sleep(0.005)
