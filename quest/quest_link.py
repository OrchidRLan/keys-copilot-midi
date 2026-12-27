"""Small stdlib adapter for hosts using the portable sound wheel.

Supply a local executable path from host configuration only. The worker lives
for the host session. The host owns access control, track identity and timing.
"""

import json
import subprocess
import threading
from pathlib import Path
from queue import Empty, Queue

_LIMIT = 32 << 20
_OPS = ("catalog", "preview", "apply", "stop", "play", "clear", "status")


def _command(params, document, notes, bpm):
    """Only the host may supply the document ID, clip data and tempo."""
    if not isinstance(params, dict) or params.get("op") not in _OPS:
        raise ValueError("Invalid sound wheel action.")
    op = params["op"]
    if op == "stop":
        return {"op": op}
    track = params.get("track", "")
    if (
        not isinstance(track, str)
        or len(track) > 128
        or (op != "catalog" and not track.strip())
    ):
        raise ValueError("Choose a named track.")
    packet = {"op": op, "track": track}
    if op == "catalog":
        query = params.get("query", "")
        if not isinstance(query, str) or len(query) > 64:
            raise ValueError("Use a shorter sound search.")
        packet.update(query=query, refresh=params.get("refresh") is True)
    if op in ("apply", "play", "clear", "status"):
        if not isinstance(document, str) or not document.strip() or len(document) > 128:
            raise ValueError("Open the current project first.")
        packet["document"] = document
    if op in ("preview", "apply", "play", "status"):
        key = params.get("id")
        if not isinstance(key, str) or not key.strip() or len(key) > 192:
            raise ValueError("Choose a sound.")
        packet["id"] = key
    if op == "play":
        if (
            not isinstance(notes, list)
            or not 0 < len(notes) <= 4096
            or type(bpm) not in (int, float)
        ):
            raise ValueError("Choose a kept MIDI clip with a tempo.")
        packet.update(notes=notes, bpm=bpm)
    return packet


def _exchange(process, packet, replies):
    # The worker may be busy before it even reads a large clip. Bound the
    # entire round trip, including the write, on Windows as well as POSIX.
    try:
        process.stdin.write(packet)
        process.stdin.flush()
        replies.put(process.stdout.readline(_LIMIT + 1))
    except (OSError, ValueError):
        replies.put(b"")


class QuestLink:
    """One serialized worker, with no implicit retry of an uncertain action."""

    def __init__(self, executable, timeout=13.0):
        self.executable = Path(executable).expanduser().resolve()
        self.timeout = timeout
        self._lock = threading.Lock()
        self._process = None
        self._closed = False

    def _start(self):
        if not self.executable.is_file():
            raise RuntimeError("Install the portable sound tool on the PC.")
        try:
            self._process = subprocess.Popen(
                [str(self.executable), "quest"],
                cwd=self.executable.parent,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            raise RuntimeError("Could not start the PC sound tool.") from exc

    def _dispose(self, abort=False):
        process, self._process = self._process, None
        if process is None:
            return
        try:
            if abort:
                # Closing a pipe while a Windows writer holds it can block.
                process.kill()
            else:
                process.stdin.close()  # EOF runs the worker's note-off cleanup.
            process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
            process.wait(timeout=2)
        finally:
            for stream in (process.stdin, process.stdout):
                try:
                    stream.close()
                except OSError:
                    pass

    def request(self, params, *, document=None, notes=None, bpm=None):
        command = _command(params, document, notes, bpm)
        packet = (
            json.dumps(command, separators=(",", ":"), allow_nan=False).encode() + b"\n"
        )
        if len(packet) > 1048576:
            raise ValueError("Clip too large for the sound tool.")
        with self._lock:
            if self._process is not None and self._process.poll() is not None:
                self._dispose()
            if command["op"] == "stop" and self._process is None:
                return {}
            if command["op"] == "status" and self._process is None:
                return {"completed": False, "playing": False}
            if self._closed:
                raise RuntimeError("The sound host has closed.")
            if self._process is None:
                self._start()
            replies = Queue(1)
            threading.Thread(
                target=_exchange, args=(self._process, packet, replies), daemon=True
            ).start()
            try:
                line = replies.get(timeout=self.timeout)
                if not line.endswith(b"\n") or len(line) > _LIMIT:
                    raise ValueError("Incomplete response")
                reply = json.loads(line)
                if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
                    raise ValueError("Malformed response")
                if reply["ok"] and not isinstance(reply.get("result"), dict):
                    raise ValueError("Missing result")
            except (Empty, ValueError, RecursionError) as exc:
                self._dispose(abort=True)
                raise RuntimeError(
                    "Sound tool did not respond. Check the track before retrying."
                ) from exc
            if not reply["ok"]:
                raise RuntimeError(
                    str(reply.get("error") or "Sound unavailable.")[:200]
                )
            return reply["result"]

    def stop(self):
        """Best effort during a disconnect or host transport stop."""
        try:
            self.request({"op": "stop"})
        except (OSError, RuntimeError, subprocess.SubprocessError):
            pass

    def close(self):
        with self._lock:
            self._closed = True
            self._dispose()
