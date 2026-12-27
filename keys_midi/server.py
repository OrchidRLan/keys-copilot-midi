"""Local monitor and MCP stdio interface with opt-in output switching."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files

import mido


def devices():
    return {"inputs": mido.get_input_names(), "outputs": mido.get_output_names()}


def monitor(engine, port, allow_output=False):
    html = files("keys_midi").joinpath("monitor.html").read_bytes()
    layout = json.dumps(engine.layout.keys()).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            # Consume short bodies before rejecting a request so Windows can
            # deliver the response without resetting a socket with unread data.
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError("Invalid request size")
                self.connection.settimeout(3)
                body = self.rfile.read(size)
            except (ValueError, OSError):
                self.send_error(400)
                return
            if not allow_output or self.path != "/sound":
                self.send_error(403)
                return
            host = self.headers.get("Host")
            if (
                host
                not in (
                    f"127.0.0.1:{self.server.server_port}",
                    f"localhost:{self.server.server_port}",
                )
                or self.headers.get("Origin") != f"http://{host}"
                or self.headers.get("Content-Type") != "application/json"
            ):
                self.send_error(403)
                return
            try:
                name = json.loads(body)
                if not isinstance(name, str):
                    raise TypeError("Choose a named sound")
                engine.select_connected(name)
            except (TypeError, ValueError, OSError, RuntimeError) as exc:
                self.send_response(400)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(str(exc).encode())
                return
            self.send_response(204)
            self.end_headers()

        def do_GET(self):
            if self.headers.get("Host") not in (
                f"127.0.0.1:{self.server.server_port}",
                f"localhost:{self.server.server_port}",
            ):
                self.send_error(403)
                return
            if self.path == "/":
                body = html
            elif self.path == "/layout":
                body = layout
            elif self.path == "/sounds":
                body = json.dumps(list(engine.routes) if allow_output else []).encode()
            elif self.path == "/state":
                body = json.dumps(engine.state()).encode()
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header(
                "Content-Type",
                ("text/html" if self.path == "/" else "application/json")
                + "; charset=utf-8",
            )
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def make_mcp(engine, allow_output=False):
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("Keys Copilot MIDI")

    @server.tool()
    def list_midi_devices() -> dict[str, list[str]]:
        """List MIDI ports visible to this computer."""
        return devices()

    @server.tool()
    def keyboard_layout() -> list[dict]:
        """Return physical positions, pitch, dimensions and key colors for visual overlays."""
        return engine.layout.keys()

    @server.tool()
    def performance_state() -> dict[str, object]:
        """Read active notes, recent releases, velocity, key duration and pedal state."""
        return engine.state()

    @server.tool()
    def sound_sources() -> dict[str, object]:
        """List the named routes configured by the player and their MIDI destinations."""
        return {
            "active": engine.state()["sound"],
            "routes": engine.catalog(),
            "switching_enabled": allow_output,
        }

    if allow_output:

        @server.tool()
        def select_sound(name: str) -> dict[str, str]:
            """Route future notes to an allowed sound. Use monitor to silence routed playback."""
            return {"selected": engine.select_connected(name)}

    return server
