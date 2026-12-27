"""Search and audition named instruments. Discovery never sends performance data."""

import re
import unicodedata
from dataclasses import dataclass, field, replace

import mido

from .portable import (
    FAMILIES,
    LIVE,
    PATCHES,
    QUICK,
    ROLAND,
    SYNTH,
    Setup,
    resolve,
    synth_port,
)

WIN = "Windows"
GO = "GO:KEYS"
DAW = "Ableton"
FILE = "Saved Set"
ALL = "All sources"


def normalize(text):
    return " ".join(
        re.findall(
            r"\w+", unicodedata.normalize("NFKC", text).casefold().replace("_", " ")
        )
    )


@dataclass(frozen=True)
class Sound:
    source: str
    name: str
    info: str
    data: dict = field(default_factory=dict)
    keywords: str = field(init=False, repr=False)

    def __post_init__(self):
        text = " ".join(
            [
                self.name,
                self.source,
                self.info,
                "Roland GOKeys" if self.source == GO else "",
                str(self.data.get("detail", "")),
            ]
        )
        object.__setattr__(self, "keywords", normalize(text))


def windows_sounds():
    return [
        Sound(WIN, name, family, {"program": PATCHES[name]})
        for family, names in FAMILIES.items()
        if family != QUICK
        for name in names
    ]


def roland_sounds(rows):
    return [
        Sound(
            GO,
            r["name"],
            f"{r['category']}  ·  {r['code']}"
            + ("  ·  Conflict" if r.get("ambiguous") else ""),
            r,
        )
        for r in rows
    ]


def live_sounds(rows):
    return [
        Sound(
            DAW,
            r["name"],
            r["detail"]
            if r["kind"] == "browser"
            else "  ·  ".join(x for x in [r.get("track", ""), r["category"]] if x),
            r,
        )
        for r in rows
    ]


def file_sounds(rows):
    return [Sound(FILE, r["name"], f"{r['track']}  ·  {r['device']}", r) for r in rows]


def search(sounds, query="", source=ALL):
    words = normalize(query)
    terms = words.split()
    hits = [
        s
        for s in sounds
        if (source == ALL or s.source == source) and all(t in s.keywords for t in terms)
    ]
    if not terms:
        return hits

    def rank(s):
        key = normalize(s.name)
        return (
            key != words,
            not key.startswith(words),
            words not in key,
            key,
            s.source,
        )

    return sorted(hits, key=rank)


def go_port(outputs):
    matches = [
        p for p in outputs if re.search(r"\bgo[ :_-]*keys\s*[35]\b", p, re.IGNORECASE)
    ]
    return matches[0] if len(matches) == 1 else None


def target(item, outputs, port="", channel=None):
    """Require an available, single destination. Never silently use a different source."""
    if item.source == WIN:
        return Setup(
            sound=SYNTH, output=synth_port(outputs), program=PATCHES[item.name]
        )
    if item.source not in (GO, DAW):
        raise ValueError("Open the Set in Live to audition this sound.")
    output = resolve(port, outputs)
    if not output or output == synth_port(outputs):
        raise ValueError("Select a connected MIDI output.")
    data = item.data
    if item.source == GO:
        if data.get("ambiguous"):
            raise ValueError(
                "Two factory names share this MIDI address. Choose another tone."
            )
        return Setup(
            sound=ROLAND,
            output=output,
            channel=4,
            program=data["program"],
            bank_msb=data["bank_msb"],
            bank_lsb=data["bank_lsb"],
            sound_name=item.name,
        )
    if data["kind"] != "track":
        raise ValueError("Add this instrument to a Live track first.")
    if channel is None:
        raise ValueError("Match the MIDI channel to the instrument track in Live.")
    return Setup(sound=LIVE, output=output, channel=channel, sound_name=item.name)


def with_input(selection, keyboard):
    return replace(
        selection,
        device=keyboard.device,
        layout=keyboard.layout,
        auto_input=keyboard.auto_input,
    )


class Audition:
    """A temporary, isolated C4. Reopen the prior route even after an output error."""

    def __init__(self, session):
        self.session = session
        self.playing = False
        self.before = None

    def start(self, config):
        self.stop()
        self.before = self.session.active
        self.playing = True
        try:
            self.session.apply(
                replace(config, device=None),
                [],
                self.session.midi.get_output_names(),
                True,
            )
            if self.session.issue:
                raise ValueError(self.session.issue)
            engine = self.session.engine
            engine.receive(mido.Message("note_on", note=60, velocity=78))
            if engine.error:
                raise OSError(engine.error)
        except Exception:
            self.stop()
            raise

    def stop(self):
        if not self.playing:
            return
        self.playing = False
        session = self.session
        try:
            session.engine.receive(mido.Message("note_off", note=60, velocity=0))
        finally:
            try:
                session.close()
            finally:
                if self.before:
                    session.apply(
                        self.before[0],
                        session.midi.get_input_names(),
                        session.midi.get_output_names(),
                        True,
                    )
                self.before = None
