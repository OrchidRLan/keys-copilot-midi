"""Portable MIDI settings, device discovery and reconnection."""

import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile

import mido

from .engine import Engine
from .layout import Layout
from .routes import Route

SYNTH = "Windows instruments"
LOCAL = "Keyboard speakers / monitor only"
LIVE = "Ableton Live"
EXTERNAL = "MIDI output / sound module"
ROLAND = "Roland GO:KEYS 3 / 5"
SOURCES = (SYNTH, ROLAND, LIVE, LOCAL, EXTERNAL)
# General MIDI program order, zero-based on the wire. Labels are for the
# Windows GS synth only. A hardware module may use a different patch map.
_GM = {
    "Piano": "Acoustic piano|Bright piano|Electric grand|Honky-tonk|Electric piano|Electric piano 2|Harpsichord|Clavinet",
    "Mallets & bells": "Celesta|Glockenspiel|Music box|Vibraphone|Marimba|Xylophone|Tubular bells|Dulcimer",
    "Organ": "Organ|Percussive organ|Rock organ|Church organ|Reed organ|Accordion|Harmonica|Tango accordion",
    "Guitar": "Nylon guitar|Steel guitar|Jazz guitar|Clean guitar|Muted guitar|Overdrive guitar|Distorted guitar|Guitar harmonics",
    "Bass": "Acoustic bass|Finger bass|Picked bass|Fretless bass|Slap bass 1|Slap bass 2|Synth bass 1|Synth bass 2",
    "Strings": "Violin|Viola|Cello|Double bass|Tremolo strings|Pizzicato strings|Harp|Timpani",
    "Ensemble": "Strings|Slow strings|Synth strings 1|Synth strings 2|Choir ah|Voice oh|Synth choir|Orchestra hit",
    "Brass": "Trumpet|Trombone|Tuba|Muted trumpet|French horn|Brass section|Synth brass 1|Synth brass 2",
    "Reeds": "Soprano sax|Alto sax|Tenor sax|Baritone sax|Oboe|English horn|Bassoon|Clarinet",
    "Pipes": "Piccolo|Flute|Recorder|Pan flute|Bottle|Shakuhachi|Whistle|Ocarina",
    "Synth leads": "Square lead|Saw lead|Calliope lead|Chiff lead|Charang lead|Voice lead|Fifths lead|Bass + lead",
    "Synth pads": "New age pad|Warm pad|Polysynth pad|Choir pad|Bowed pad|Metallic pad|Halo pad|Sweep pad",
    "Synth effects": "Rain|Soundtrack|Crystal|Atmosphere|Brightness|Goblins|Echoes|Sci-fi",
    "World": "Sitar|Banjo|Shamisen|Koto|Kalimba|Bagpipe|Fiddle|Shanai",
    "Percussion": "Tinkle bell|Agogo|Steel drums|Woodblock|Taiko|Melodic tom|Synth drum|Reverse cymbal",
    "Sound effects": "Fret noise|Breath noise|Seashore|Birds|Telephone|Helicopter|Applause|Gunshot",
}
PROGRAMS = tuple(name for row in _GM.values() for name in row.split("|"))
PATCHES = {name: number for number, name in enumerate(PROGRAMS)}
QUICK = "Quick picks"
FAMILIES = {
    QUICK: [PROGRAMS[i] for i in (0, 4, 16, 24, 32, 40, 48, 73)],
    **{family: row.split("|") for family, row in _GM.items()},
}
SIZES = {25: 48, 32: 41, 37: 48, 49: 36, 61: 36, 73: 24, 76: 28, 88: 21}
SETTINGS = "Keys Copilot.local.json"


def settings_path():
    folder = (
        Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()
    )
    return folder / SETTINGS


def resolve(saved, ports):
    """WinMM can renumber port suffixes when a device is unplugged."""
    if not saved:
        return None
    if ports.count(saved) == 1:
        return saved

    def stem(name):
        return re.sub(r" \d+$", "", name).casefold()

    similar = [p for p in ports if stem(p) == stem(saved)]
    return similar[0] if len(similar) == 1 else None


def synth_port(outputs):
    return next(
        (p for p in outputs if p.casefold().startswith("microsoft gs wavetable synth")),
        None,
    )


@dataclass(frozen=True)
class Setup:
    device: str | None = None
    layout: Layout = field(default_factory=Layout)
    sound: str = LOCAL
    output: str | None = None
    channel: int = 1
    program: int | None = None
    auto_input: bool = True
    bank_msb: int | None = None
    bank_lsb: int | None = None
    sound_name: str = ""

    def __post_init__(self):
        if type(self.auto_input) is not bool or not isinstance(self.layout, Layout):
            raise ValueError("Invalid keyboard settings")
        if self.output is not None and not isinstance(self.output, str):
            raise ValueError("Choose a MIDI output")
        if self.device is not None and (
            not isinstance(self.device, str) or not self.device.strip()
        ):
            raise ValueError("Choose an input")
        if self.sound not in SOURCES:
            raise ValueError("Choose a sound source")
        if not isinstance(self.sound_name, str) or len(self.sound_name) > 512:
            raise ValueError("Invalid sound name")
        if self.sound == ROLAND:
            if (
                self.channel != 4
                or None in (self.bank_msb, self.bank_lsb, self.program)
                or not self.sound_name
            ):
                raise ValueError("Choose a GO:KEYS tone in Browse sounds.")
        elif self.bank_msb is not None or self.bank_lsb is not None:
            raise ValueError("Use a GO:KEYS tone for bank selection.")
        if self.sound == SYNTH and (
            self.program not in PATCHES.values() or not synth_port([self.output or ""])
        ):
            raise ValueError("Select an available Windows instrument")
        if self.sound == LOCAL:
            if self.output or self.program is not None:
                raise ValueError("Keyboard monitoring uses no MIDI output")
        else:
            self.route()
            if (
                self.device
                and self.output
                and resolve(self.device, [self.output])
                and self.sound == LIVE
            ):
                raise ValueError("Choose a different Live port to avoid MIDI feedback")

    def route(self):
        if self.sound == LOCAL:
            return None
        kind = {
            SYNTH: "software",
            LIVE: "live",
            EXTERNAL: "hardware",
            ROLAND: "hardware",
        }[self.sound]
        return Route(
            kind, self.output, self.channel, self.program, self.bank_msb, self.bank_lsb
        )

    def save(self, path):
        record = asdict(self)
        record["version"] = 1
        temp = None
        try:
            with NamedTemporaryFile(
                mode="w", dir=path.parent, delete=False, encoding="utf-8"
            ) as f:
                temp = Path(f.name)
                json.dump(record, f, ensure_ascii=False, indent=2)
            os.replace(temp, path)
        finally:
            if temp:
                temp.unlink(missing_ok=True)

    @classmethod
    def load(cls, path):
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or record.pop("version", None) != 1:
            raise ValueError("Unsupported settings format")
        record["layout"] = Layout(**record["layout"])
        return cls(**record)


class Session:
    """Only use the selected ports. Disconnects never redirect notes to another instrument."""

    def __init__(self, midi=mido):
        self.midi = midi
        self.engine = Engine(midi=midi)
        self.input = None
        self.active = None
        self.learned = None
        self.endpoints = None
        self.issue = ""

    def learn(self):
        self.endpoints = []
        self.learned = None

    def receive(self, message):
        endpoints = self.endpoints
        if endpoints is not None:
            if message.type == "note_on" and message.velocity:
                if not endpoints or message.note <= endpoints[0]:
                    self.endpoints = [message.note]
                else:
                    low = endpoints[0]
                    self.learned = Layout(low, message.note - low + 1)
                    self.endpoints = None
            return
        self.engine.receive(message)

    def close(self):
        self.active = None
        self.endpoints = None
        self.learned = None
        port, self.input = self.input, None
        try:
            if port is not None:
                port.close()
        finally:
            self.engine.reset()

    def apply(self, setup, inputs, outputs, force=False):
        source = resolve(setup.device, inputs)
        dest = resolve(setup.output, outputs)
        identity = (setup, source, dest)
        if not force and self.active == identity and not self.engine.error:
            return
        self.close()
        self.issue = ""
        self.engine.layout = setup.layout
        self.engine.error = None
        if setup.device and not source:
            self.issue = (
                "Waiting for the saved keyboard. Reconnect it or choose another input."
            )
            self.active = identity
            return
        if source:
            try:
                self.input = self.midi.open_input(source, callback=self.receive)
                self.engine.source = source
            except (OSError, RuntimeError) as exc:
                self.issue = (
                    f"Cannot open the keyboard. Close other MIDI apps and retry. {exc}"
                )
                return
        if setup.output and not dest:
            self.issue = "Output disconnected. Reconnect it or change the sound source."
        elif dest:
            spec = asdict(setup.route())
            spec["port"] = dest
            self.engine.routes = {setup.sound: Route(**spec)}
            try:
                self.engine.select(setup.sound)
            except (ValueError, RuntimeError, OSError) as exc:
                self.issue = f"Cannot open the output. Choose another port. {exc}"
                return
        self.active = identity
