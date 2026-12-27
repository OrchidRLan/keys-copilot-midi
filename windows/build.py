"""Run from a fresh Windows x64 venv with the MIDI, MCP and PyInstaller dependencies."""

import argparse
import hashlib
import importlib.metadata as md
import shutil
import struct
import subprocess
import sys
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
APP = "Keys Copilot MIDI"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]


def app_icon(dest):
    """Encode the monitor's three-bar mark as a native Windows application icon."""
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / "app.ico"
    size = 64
    pixels = bytearray()
    for y in reversed(range(size)):
        for x in range(size):
            dx, dy = max(0, 16 - x, x - 47), max(0, 16 - y, y - 47)
            color = (145, 72, 22, 255) if dx * dx + dy * dy < 256 else (0, 0, 0, 0)
            for column, top in [(17, 28), (32, 12), (47, 21)]:
                if (x - column) ** 2 + max(0, top - y, y - 47) ** 2 <= 16:
                    color = (218, 240, 133, 255)
            pixels.extend(color)
    data = (
        struct.pack(
            "<IiiHHIIiiII", 40, size, 2 * size, 1, 32, 0, len(pixels), 0, 0, 0, 0
        )
        + pixels
        + bytes(size * size // 8)
    )
    path.write_bytes(
        struct.pack("<HHHBBBBHHII", 0, 1, 1, size, size, 0, 0, 1, 32, len(data), 22)
        + data
    )
    return path


def freeze(dest, name, script, gui):
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onedir",
        "--noupx",
        "--log-level",
        "WARN",
        "--name",
        name,
        "--distpath",
        str(dest),
        "--workpath",
        str(dest / "work"),
        "--specpath",
        str(dest / "spec"),
        "--paths",
        str(ROOT),
        "--hidden-import",
        "mido.backends.rtmidi",
        "--exclude-module",
        "pytest",
    ]
    if gui:
        args += [
            "--windowed",
            "--exclude-module",
            "mcp",
            "--icon",
            str(app_icon(dest)),
            "--add-data",
            str(HERE / "KeysCopilotSounds/__init__.py") + ";windows/KeysCopilotSounds",
        ]
    else:
        args += [
            "--console",
            "--exclude-module",
            "tkinter",
            "--add-data",
            str(ROOT / "keys_midi/monitor.html") + ";keys_midi",
            "--copy-metadata",
            "mcp",
        ]
    subprocess.run([*args, str(HERE / script)], cwd=ROOT, check=True)


def notices(folder):
    folder.mkdir()
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", folder / "Python.txt")
    shutil.copy2(
        Path(sys.base_prefix) / "tcl/tk8.6/license.terms", folder / "Tcl-Tk.txt"
    )
    for dist in md.distributions():
        if dist.name in {"keys-copilot-midi", "pytest", "ruff"}:
            continue
        for item in dist.files or []:
            if "dist-info" not in str(item) and dist.name != "pywin32":
                continue
            if item.name.lower().startswith(
                ("license", "copying", "notice")
            ) and item.suffix not in (".py", ".pyc"):
                source = Path(dist.locate_file(item))
                if source.is_file():
                    shutil.copy2(
                        source, folder / f"{dist.name}-{dist.version}-{item.name}"
                    )


def package(dest):
    app = dest / APP
    shutil.copytree(dest / "keys-midi", app / "Tools")
    (app / "Tools/examples").mkdir()
    for name in ("grand.json", "studio.json"):
        shutil.copy2(ROOT / "examples" / name, app / "Tools/examples" / name)
    shutil.copy2(ROOT / "README.md", app / "Tools/README.md")
    for name in (
        "README.md",
        "quest_link.py",
        "SoundWheel.cs",
        "Unity/WheelInput.cs",
        "Unity/WheelOrbit.cs",
    ):
        artifact = app / "Tools/Quest" / name
        artifact.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(ROOT / "quest" / name, artifact)
    shutil.copy2(ROOT / "LICENSE", app / "LICENSE.txt")
    shutil.copy2(HERE / "Start here.txt", app / "Start here.txt")
    notices(app / "Tools/Licenses")
    archive = dest / f"Keys-Copilot-MIDI-{VERSION}-Windows-x64.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=7) as z:
        for file in sorted(app.rglob("*")):
            if file.is_file():
                if file.name.endswith(
                    (".local.json", ".log", ".env", ".key", ".als", ".pdf")
                ):
                    raise ValueError("Local settings must not be distributed")
                z.write(file, file.relative_to(dest))
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(
        f"{sha}  {archive.name}\n", encoding="ascii"
    )
    print(archive, sha)


if __name__ == "__main__":
    if sys.platform != "win32" or struct.calcsize("P") != 8:
        raise SystemExit("Build with 64-bit Python on Windows")
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--part", choices=["tools", "app", "all"], default="all")
    args = parser.parse_args()
    dest = args.output.resolve()
    if args.part in ("all", "tools"):
        freeze(dest, "keys-midi", "cli_entry.py", False)
    if args.part in ("all", "app"):
        freeze(dest, APP, "start.py", True)
        package(dest)
