"""Translate a human-readable sound name to a single explicit MIDI destination."""

from dataclasses import dataclass

from mido import Message

from .layout import integer


@dataclass(frozen=True)
class Route:
    kind: str
    port: str
    channel: int
    program: int | None = None
    bank_msb: int | None = None
    bank_lsb: int | None = None

    def __post_init__(self):
        if self.kind not in ("live", "hardware", "software"):
            raise ValueError("Use live, hardware or software")
        if not isinstance(self.port, str) or not self.port.strip():
            raise ValueError("An exact MIDI output name is required")
        integer(self.channel, 1, 16)
        for number in (self.bank_msb, self.bank_lsb, self.program):
            if number is not None:
                integer(number)
        if self.program is None and (
            self.bank_msb is not None or self.bank_lsb is not None
        ):
            raise ValueError("Bank selection requires a program")
        if self.kind == "live" and self.program is not None:
            raise ValueError("Use one preconfigured Live track per channel")

    def setup(self):
        channel = self.channel - 1
        for control, value in ((0, self.bank_msb), (32, self.bank_lsb)):
            if value is not None:
                yield Message(
                    "control_change", channel=channel, control=control, value=value
                )
        if self.program is not None:
            yield Message("program_change", channel=channel, program=self.program)


def match_port(request, ports):
    if not isinstance(request, str) or not request.strip():
        raise ValueError("Choose a MIDI input")
    exact = [p for p in ports if p == request]
    matches = exact or [p for p in ports if request.casefold() in p.casefold()]
    if len(matches) != 1:
        raise ValueError(
            f"Expected one input matching {request!r}. Available ports: {ports}"
        )
    return matches[0]
