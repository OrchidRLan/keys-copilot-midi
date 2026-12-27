"""Read a physical port or subscribe to the loopback Keys Copilot bridge."""

import json
import socket
import time
from contextlib import contextmanager
from dataclasses import asdict
from threading import Event, Thread

import mido

from .layout import Layout
from .routes import match_port


def learn(port, width_mm, timeout=30):
    """The player presses the two outermost keys, left to right."""
    ends = []
    deadline = time.monotonic() + timeout
    while len(ends) < 2:
        for msg in port.iter_pending():
            if msg.type == "note_on" and msg.velocity:
                ends.append(msg.note)
                if len(ends) == 2:
                    break
        if time.monotonic() >= deadline:
            raise TimeoutError(
                "No complete range received. Check the input and try again."
            )
        time.sleep(0.01)
    if ends[1] <= ends[0]:
        raise ValueError("Play the lowest key first, then the highest")
    return asdict(Layout(ends[0], ends[1] - ends[0] + 1, width_mm))


def bridge_message(data):
    event = data.get("event")
    if event in ("note_on", "note_off"):
        return mido.Message(event, note=data["pitch"], velocity=data.get("velocity", 0))
    if event == "cc":
        return mido.Message(
            "control_change", control=data["control"], value=data["value"]
        )
    return None


def _listen(sock, stop, engine):
    buf = bytearray()
    sock.settimeout(0.25)
    while not stop.is_set():
        try:
            chunk = sock.recv(16384)
        except TimeoutError:
            continue
        if not chunk:
            raise ConnectionError("Bridge disconnected")
        buf.extend(chunk)
        if len(buf) > 1024 * 1024:
            raise ValueError("Oversized bridge line")
        while b"\n" in buf:
            raw, _, buf = buf.partition(b"\n")
            if raw.strip():
                message = bridge_message(json.loads(raw))
                if message is not None:
                    engine.receive(message)


@contextmanager
def connected(engine, source=None, bridge=None):
    """Own a single input. Loss of the input disarms output until selected again."""
    stop = Event()
    if source is not None and bridge is not None:
        raise ValueError("Choose one input")
    if source is None and bridge is None:
        try:
            yield
        finally:
            engine.reset()
        return

    def watch():
        while not stop.is_set():
            try:
                if bridge is not None:
                    with socket.create_connection(
                        ("127.0.0.1", bridge), timeout=2
                    ) as sock:
                        engine.source = f"Bridge on {bridge}"
                        engine.error = None
                        _listen(sock, stop, engine)
                else:
                    name = match_port(source, mido.get_input_names())
                    with mido.open_input(name, callback=engine.receive):
                        engine.source = name
                        engine.error = None
                        while not stop.wait(1):
                            if name not in mido.get_input_names():
                                raise ConnectionError("Keyboard disconnected")
            except (
                OSError,
                ValueError,
                RuntimeError,
                TypeError,
                KeyError,
                AttributeError,
            ) as exc:
                engine.error = str(exc)
            finally:
                try:
                    engine.reset()
                except (OSError, RuntimeError) as exc:
                    engine.error = str(exc)
            stop.wait(2)

    worker = Thread(target=watch, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=3)
        engine.reset()
