"""Install only the optional KeysCopilotSounds control surface in a chosen User Library."""

import hashlib
import os
import re
import secrets
import sys
import tempfile
from pathlib import Path

NAME = "KeysCopilotSounds"
_V030 = "237f3b2a2409d844ae74b654c794fab0e15d29dfc29bd15154b9c4c76a5881d0"


def script_file():
    root = (
        Path(sys._MEIPASS)
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[1]
    )
    return root / "windows" / NAME / "__init__.py"


def default_library():
    docs = Path.home() / "Documents"
    if sys.platform == "win32":
        import ctypes

        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
            docs = Path(buf.value)
    return docs / "Ableton" / "User Library"


def location_file():
    # Keep pairing data on the host. Moving the portable app must not share access.
    return (
        Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share"))
        / "KeysCopilotMIDI"
        / "user-library.txt"
    )


def library():
    try:
        path = Path(location_file().read_text(encoding="utf-8"))
        if path.is_absolute() and path.is_dir():
            return path
    except (OSError, ValueError):
        pass
    return default_library()


def token_at(folder):
    try:
        key = (
            (folder / "Remote Scripts" / NAME / "pairing.key")
            .read_text(encoding="ascii")
            .strip()
        )
        return key if re.fullmatch("[a-f0-9]{64}", key) else ""
    except (OSError, ValueError):
        return ""


def install(folder):
    if not folder.is_dir():
        raise ValueError("Select your existing Ableton User Library folder.")
    target = folder / "Remote Scripts" / NAME
    source = script_file().read_bytes()
    dest = target / "__init__.py"
    key_path = target / "pairing.key"
    existing = dest.read_bytes().replace(b"\r\n", b"\n") if dest.exists() else None
    upgrade = existing is not None and existing != source.replace(b"\r\n", b"\n")
    if upgrade and hashlib.sha256(existing).hexdigest() != _V030:
        raise ValueError(
            "A different helper already exists. Back up its folder and move it before installing."
        )
    if key_path.exists() and not token_at(folder):
        raise ValueError(
            "The existing helper has a different pairing file. Back it up before reinstalling."
        )
    target.mkdir(parents=True, exist_ok=True)
    if upgrade:
        # Only upgrade the unmodified 0.3 release. A failed write must leave
        # the installed control surface and pairing key intact.
        with tempfile.NamedTemporaryFile(dir=target, delete=False) as staged:
            pending = Path(staged.name)
            try:
                staged.write(source)
                staged.close()
                if dest.read_bytes().replace(b"\r\n", b"\n") != existing:
                    raise ValueError(
                        "The installed script changed. Check Live setup again."
                    )
                pending.replace(dest)
            finally:
                pending.unlink(missing_ok=True)
    elif not dest.exists():
        with dest.open("xb") as f:
            f.write(source)
    if not key_path.exists():
        with key_path.open("x", encoding="ascii") as f:
            f.write(secrets.token_hex(32))
    config = location_file()
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(str(folder.resolve()), encoding="utf-8")
    return target
