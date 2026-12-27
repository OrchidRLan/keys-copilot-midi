"""Command line for the monitor, calibration, and MCP server."""

import argparse
import json
import sys
import time
from pathlib import Path
from threading import Thread

import mido

from .check import assess, sample
from .engine import Engine
from .inputs import connected, learn
from .layout import Layout, integer
from .routes import match_port
from .server import devices, make_mcp, monitor


def parser():
    p = argparse.ArgumentParser(prog="keys-midi")
    modes = p.add_subparsers(dest="mode", required=True)
    modes.add_parser("ports", help="list local MIDI inputs and outputs")
    modes.add_parser("quest", help="serve a local Quest bridge over standard input")
    calibration = modes.add_parser(
        "learn", help="save the range of the two outermost keys"
    )
    calibration.add_argument("--input", required=True)
    calibration.add_argument("--width-mm", type=float, required=True)
    calibration.add_argument("--save", type=Path, required=True)
    for name in ("layout", "monitor", "mcp", "check"):
        cmd = modes.add_parser(name)
        cmd.add_argument("--profile", type=Path)
        if name == "layout":
            continue
        if name == "check":
            cmd.add_argument("--input")
            cmd.add_argument("--seconds", type=int, default=60)
            continue
        group = cmd.add_mutually_exclusive_group()
        group.add_argument("--input", help="exact port name or unique substring")
        group.add_argument(
            "--bridge", type=int, metavar="PORT", help="subscribe to local XR bridge"
        )
        cmd.add_argument(
            "--allow-output",
            action="store_true",
            help="allow switching named sound routes",
        )
        if name == "monitor":
            cmd.add_argument("--port", type=int, default=8765)
            cmd.add_argument("--sound", help="activate a named route on startup")
        else:
            cmd.add_argument(
                "--monitor-port", type=int, help="also serve the local monitor"
            )
    return p


def run(args):
    if args.mode == "quest":
        from .quest import serve

        return serve()
    if args.mode == "ports":
        print(json.dumps(devices(), indent=2))
        return
    if args.mode == "learn":
        name = match_port(args.input, mido.get_input_names())
        with mido.open_input(name) as port:
            print("Play the far left key, then the far right key.", file=sys.stderr)
            config = {"input": name, "layout": learn(port, args.width_mm), "routes": {}}
        with args.save.open("x", encoding="utf-8") as stream:
            json.dump(config, stream, indent=2)
        print(f"Saved {args.save}")
        return
    config = (
        json.loads(args.profile.read_text(encoding="utf-8")) if args.profile else {}
    )
    if not isinstance(config, dict) or config.keys() - {
        "layout",
        "routes",
        "input",
        "channel",
    }:
        raise ValueError("Profile keys: layout, routes, input, channel")
    engine = Engine(
        Layout(**config.get("layout", {})), config.get("routes"), config.get("channel")
    )
    if args.mode == "layout":
        print(json.dumps(engine.layout.keys(), indent=2))
        return
    if args.mode == "check":
        integer(args.seconds, 1, 600)
        name = match_port(args.input or config.get("input"), mido.get_input_names())
        with mido.open_input(name) as port:
            print(
                f"Play and release every key, vary velocity and cycle the sustain pedal within {args.seconds} seconds.",
                file=sys.stderr,
            )
            result = assess(
                sample(port, args.seconds), engine.layout, config.get("channel")
            )
        print(json.dumps(result, indent=2))
        return
    if args.bridge is not None:
        integer(args.bridge, 1, 65535)
    source = None if args.bridge is not None else args.input or config.get("input")
    if source is not None and (not isinstance(source, str) or not source.strip()):
        raise ValueError("Invalid input name")
    with connected(engine, source, args.bridge):
        if args.mode == "mcp":
            server = make_mcp(engine, args.allow_output)
            if args.monitor_port is None:
                server.run(transport="stdio")
            else:
                with monitor(engine, args.monitor_port, args.allow_output) as http:
                    Thread(target=http.serve_forever, daemon=True).start()
                    try:
                        server.run(transport="stdio")
                    finally:
                        http.shutdown()
            return
        if args.sound:
            for _ in range(50):
                if engine.source is not None:
                    break
                time.sleep(0.1)
            if engine.source is None:
                raise ValueError(engine.error or "Choose an input before routing notes")
            engine.select_connected(args.sound)
        with monitor(engine, args.port, args.allow_output) as http:
            print(f"Open http://127.0.0.1:{http.server_port}/", flush=True)
            http.serve_forever()


def main():
    p = parser()
    try:
        run(p.parse_args())
    except KeyboardInterrupt:
        pass
    except (
        ValueError,
        TypeError,
        OSError,
        ImportError,
        RuntimeError,
        AttributeError,
    ) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
