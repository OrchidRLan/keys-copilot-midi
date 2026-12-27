"""Pure geometry in millimetres, relative to the left edge of the keybed."""

import math
from dataclasses import dataclass

NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def integer(n, low=0, high=127):
    if type(n) is not int or not low <= n <= high:
        raise ValueError(f"Expected an integer in {low}..{high}, got {n!r}")
    return n


def black(note):
    return "#" in NAMES[note % 12]


def label(note):
    return f"{NAMES[note % 12]}{note // 12 - 1}"


@dataclass(frozen=True)
class Layout:
    lowest: int = 36
    count: int = 61
    width_mm: float | None = None
    white_depth_mm: float = 140
    black_depth_mm: float = 90
    black_ratio: float = 0.55

    def __post_init__(self):
        integer(self.lowest)
        integer(self.count, 1, 128 - self.lowest)
        for v in (
            self.width_mm if self.width_mm is not None else 1,
            self.white_depth_mm,
            self.black_depth_mm,
            self.black_ratio,
        ):
            if type(v) not in (int, float) or not math.isfinite(v) or v <= 0:
                raise ValueError("Measurements must be finite and positive")
        if self.black_depth_mm > self.white_depth_mm or self.black_ratio >= 1:
            raise ValueError("Black keys must fit the white keys")

    def keys(self):
        rows = []
        whites = 0
        for n in range(self.lowest, self.lowest + self.count):
            dark = black(n)
            w = self.black_ratio if dark else 1
            rows.append((n, whites - w / 2 if dark else whites, w))
            whites += not dark
        left = min(x for _, x, _ in rows)
        span = max(x + w for _, x, w in rows) - left
        unit = self.width_mm / span if self.width_mm is not None else 23.5
        return [
            {
                "note": n,
                "name": label(n),
                "black": black(n),
                "center_mm": round((x - left + w / 2) * unit, 5),
                "width_mm": round(w * unit, 5),
                "depth_mm": self.black_depth_mm if black(n) else self.white_depth_mm,
            }
            for n, x, w in rows
        ]
