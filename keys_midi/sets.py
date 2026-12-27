"""Read instrument labels from saved Live Sets without opening Live or any devices."""

import gzip
import zlib
from pathlib import Path, PureWindowsPath
from urllib.parse import parse_qs
from xml.parsers import expat

_MAX_XML = 128 * 1024 * 1024
_MAX_DEPTH = 128
_MAX_TRACKS = 4096
_TRACKS = ["Ableton", "LiveSet", "Tracks"]
_DEVICES = ["DeviceChain", "DeviceChain", "Devices"]
_PLUGIN_LABELS = {"PlugName", "Name", "NumAudioInputs", "NumAudioOutputs", "DeviceType"}
_INSTRUMENTS = {
    "InstrumentGroupDevice": "Instrument Rack",
    "DrumGroupDevice": "Drum Rack",
    "ExternalInstrument": "External Instrument",
    "OriginalSimpler": "Simpler",
    "MultiSampler": "Sampler",
    "UltraAnalog": "Analog",
    "Collision": "Collision",
    "Drift": "Drift",
    "DrumCell": "Drum Sampler",
    "InstrumentImpulse": "Impulse",
    "InstrumentVector": "Wavetable",
    "LoungeLizard": "Electric",
    "Meld": "Meld",
    "Operator": "Operator",
    "StringStudio": "Tension",
    "MxDeviceInstrument": "Max Instrument",
}


def _preset_name(value):
    # Names only. Never resolve, open or expose a path from the project.
    path = PureWindowsPath(value)
    if path.suffix.lower() in {".adg", ".adv", ".vstpreset", ".fxp", ".aupreset"}:
        return path.stem
    return ""


def _sound(tag, fields):
    branch = fields.get("BranchDeviceId", "")
    kind = branch.partition("?")[0].split(":")
    if "audiofx" in kind or "midifx" in kind:
        return None
    label = _INSTRUMENTS.get(tag)
    if "instr" in kind:
        query = parse_qs(branch.partition("?")[2])
        label = query.get(
            "n", [label or ("Plug-in" if tag == "PluginDevice" else tag)]
        )[0]
    if tag == "PluginDevice":
        # Older Sets can omit BranchDeviceId. Avoid claiming audio effects or
        # MIDI processors as instruments when the type isn't identifiable.
        if not label and (
            fields.get("NumAudioInputs") != "0"
            or fields.get("NumAudioOutputs") == "0"
            or fields.get("DeviceType") == "2"
        ):
            return None
        label = fields.get("PlugName") or fields.get("Name") or label or "Plug-in"
    if not label:
        return None
    name = fields.get("UserName") or fields.get("preset") or label
    return {"name": name, "device": label}


class _Reader:
    """Keep only current top-level device labels. Ignore Rack layers and clips."""

    def __init__(self):
        self.path = []
        self.found_tracks = False
        self.index = -1
        self.rows = []
        self.sound = None
        self.track = ""
        self.fields = {}

    def start(self, tag, attrs):
        path = self.path
        if len(path) >= _MAX_DEPTH or len(tag) > 256:
            raise ValueError("Live Set XML nesting or tag size exceeds the limit.")
        path.append(tag)
        depth = len(path)
        if depth == 3 and path == _TRACKS:
            self.found_tracks = True
        if depth < 4 or path[:3] != _TRACKS:
            return
        if depth == 4:
            if tag not in ("ReturnTrack", "MasterTrack", "MainTrack"):
                self.index += 1
                if self.index >= _MAX_TRACKS:
                    raise ValueError("Too many tracks in this Live Set.")
            self.track, self.sound = "", None
            return
        if path[3] != "MidiTrack" or depth < 6:
            return
        if depth == 6 and path[4] == "Name" and tag in ("EffectiveName", "UserName"):
            value = attrs.get("Value", "")[:256].strip()
            if value and (not self.track or tag == "UserName"):
                self.track = value
            return
        if self.sound or depth < 8 or path[4:7] != _DEVICES:
            return
        if depth == 8:
            self.fields = {}
            return
        if "Value" not in attrs or "Devices" in path[8:]:
            return
        if (depth == 9 and tag == "UserName") or (
            depth == 11 and path[8] == "PluginDesc" and tag in _PLUGIN_LABELS
        ):
            self.fields[tag] = attrs["Value"][:256].strip()
        elif path[8] == "SourceContext" and tag == "BranchDeviceId":
            self.fields[tag] = attrs["Value"][:1024]
        elif path[8] == "LastPresetRef" and tag in ("Path", "RelativePath"):
            name = _preset_name(attrs["Value"][:4096])
            if name:
                self.fields["preset"] = name[:256]

    def end(self, tag):
        path = self.path
        if len(path) in (4, 8) and path[:3] == _TRACKS and path[3] == "MidiTrack":
            if len(path) == 8 and path[4:7] == _DEVICES and not self.sound:
                self.sound = _sound(tag, self.fields)
            elif len(path) == 4 and self.sound:
                self.rows.append(
                    {
                        **self.sound,
                        "index": self.index,
                        "track": self.track or f"Track {self.index + 1}",
                    }
                )
        path.pop()


def _reject_doctype(*_args):
    raise ValueError("Live Set must not contain XML document type declarations.")


def read_set(path: Path) -> list[dict]:
    """Return one instrument per MIDI track with a zero-based Live track index.

    Results describe the saved file only. No clip data, device states or
    external assets are materialized, and Live is never contacted.
    """
    reader = _Reader()
    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = _reject_doctype
    parser.StartElementHandler = reader.start
    parser.EndElementHandler = reader.end
    try:
        with path.open("rb") as raw:
            if raw.seek(0, 2) > _MAX_XML:
                raise ValueError("Live Set file is too large.")
            raw.seek(0)
            with gzip.GzipFile(fileobj=raw, mode="rb") as stream:
                remaining = _MAX_XML
                while block := stream.read(min(65536, remaining + 1)):
                    remaining -= len(block)
                    if remaining < 0:
                        raise ValueError("Decompressed Live Set is too large.")
                    parser.Parse(block, False)
                parser.Parse(b"", True)
    except (
        EOFError,
        gzip.BadGzipFile,
        zlib.error,
        expat.ExpatError,
        LookupError,
    ) as exc:
        raise ValueError("Cannot read this Ableton Live Set.") from exc
    if not reader.found_tracks:
        raise ValueError("Missing Ableton Live Set track list.")
    return reader.rows
