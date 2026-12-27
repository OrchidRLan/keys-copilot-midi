"""Named GO:KEYS 3/5 sounds from Roland's version 01 tone list.

This is a model-specific catalog, not a dump from an attached keyboard. The
keyboard receives MIDI on channel 4. The list's PC column is one-based.
"""

import hashlib
import io
import json
import os
import re
from collections import Counter
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

TONE_LIST = "https://static.roland.com/assets/media/pdf/GOKEYS_ToneList_multi01_W.pdf"
CACHE_NAME = "go-keys-tones.local.json"
TONE_COUNT = 1154
TIMEOUT = 10
_PDF_SHA256 = "e1c5419698c3fe9045872deb4d0a35783181330a71398e92037e11636377df57"
_CACHE_SHA256 = "5fea9f302e2c5d700c660297aa05508844a6fff7b2e75888654ce901ab29995c"
# The 74 CD drum kits are separate from the 317 preset and 837 common tones.
_ROW = re.compile(
    r"(.+?)\s+((?:PR|CM)\d{3})\s+(.+?)\s+(\d{1,3})\s+(\d{1,3})\s+(\d{1,3})"
)
_STARTER = """Ac.Piano PR001 Concert Piano 71 96 1
E.Piano1 PR022 70s Suitcase 71 96 22
Ac.Guitar CM156 Nylon Gtr 1 87 86 28
Ac.Bass CM213 Acoustic Bass 87 86 85
Solo Strings CM307 Violin 87 87 51
Flute PR284 Soloistic Flute 71 98 28"""


def _rows(lines):
    by_code = {}
    addresses = Counter()
    for line in lines:
        match = _ROW.fullmatch(" ".join(line.split()))
        if not match:
            continue
        category, code, name, msb, lsb, pc = match.groups()
        address = int(msb), int(lsb), int(pc) - 1
        if not all(0 <= number <= 127 for number in address):
            raise ValueError(f"Invalid Roland program for {code}.")
        entry = {
            "name": name,
            "category": category,
            "code": code,
            "bank_msb": address[0],
            "bank_lsb": address[1],
            "program": address[2],
        }
        if code in by_code:
            if by_code[code] != entry:
                raise ValueError(f"Conflicting Roland entries for {code}.")
            continue
        by_code[code] = entry
        addresses[address] += 1

    # Version 01 assigns the same addresses to PR018–020 and PR023–025.
    # Preserve both names for search, but do not guess which one will sound.
    for entry in by_code.values():
        key = entry["bank_msb"], entry["bank_lsb"], entry["program"]
        entry["ambiguous"] = addresses[key] > 1
    return list(by_code.values())


def _download():
    try:
        with urlopen(TONE_LIST, timeout=TIMEOUT) as response:
            data = response.read(1024 * 1024 + 1)
    except (OSError, HTTPException) as exc:
        raise ValueError(
            "Could not reach Roland. Check your connection and try again."
        ) from exc
    # Pin the PDF before parsing. Reject new editions until their mappings
    # have been checked against the published catalog.
    if hashlib.sha256(data).hexdigest() != _PDF_SHA256:
        raise ValueError("The Roland tone list is incomplete or has changed.")
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("The Roland catalog requires pypdf.") from exc

    pdf = PdfReader(io.BytesIO(data))
    tones = _rows(
        line for page in pdf.pages for line in page.extract_text().splitlines()
    )
    if len(tones) != TONE_COUNT:
        raise ValueError("Could not read all 1,154 Roland tones.")
    return tones


def load_catalog(folder: Path, download: bool = False) -> list[dict]:
    """Read the validated cache, or fetch it once when requested.

    Without a cache or download permission, return six starter sounds.
    Call off the UI thread when allowing downloads.
    """
    path = Path(folder) / CACHE_NAME
    try:
        with path.open("rb") as fh:
            data = fh.read(256 * 1024)
        if hashlib.sha256(data).hexdigest() == _CACHE_SHA256:
            return json.loads(data)
    except OSError:
        pass

    if not download:
        return _rows(_STARTER.splitlines())

    tones = _download()
    payload = json.dumps(tones, separators=(",", ":")).encode("ascii")
    if hashlib.sha256(payload).hexdigest() != _CACHE_SHA256:
        raise ValueError("Could not verify the Roland tone names and programs.")
    temp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as fh:
            temp = Path(fh.name)
            fh.write(payload)
        os.replace(temp, path)
    except OSError as exc:
        raise ValueError(
            "Save the app in a writable folder to cache Roland tones."
        ) from exc
    finally:
        if temp:
            temp.unlink(missing_ok=True)
    return tones
