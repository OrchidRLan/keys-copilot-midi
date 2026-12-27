"""Launch a real stdio client against the CLI, without requiring any hardware."""

import asyncio
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROFILE = Path(__file__).resolve().parents[1] / "examples/studio.json"


async def session_with_bridge():
    disconnected = asyncio.Event()

    async def send_note(reader, writer):
        try:
            writer.write(b'{"event":"note_on","pitch":')
            await writer.drain()
            await asyncio.sleep(0.05)
            writer.write(b'60,"velocity":101}\n')
            await writer.drain()
            await reader.read()
        finally:
            writer.close()
            disconnected.set()

    async with await asyncio.start_server(send_note, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        args = [
            "-m",
            "keys_midi.cli",
            "mcp",
            "--bridge",
            str(port),
            "--profile",
            str(PROFILE),
        ]
        params = StdioServerParameters(command=sys.executable, args=args)
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = await client.list_tools()
            assert {t.name for t in tools.tools} == {
                "keyboard_layout",
                "sound_sources",
                "performance_state",
                "list_midi_devices",
            }
            result = await client.call_tool("keyboard_layout", {})
            assert len(result.structuredContent["result"]) == 61
            catalog = await client.call_tool("sound_sources", {})
            assert catalog.structuredContent["routes"]["Flute / Live"]["channel"] == 4
            for _ in range(50):
                result = await client.call_tool("performance_state", {})
                if result.structuredContent["held"]:
                    break
                await asyncio.sleep(0.05)
            assert result.structuredContent["held"][0]["velocity"] == 101
        await asyncio.wait_for(disconnected.wait(), 5)


def test_stdio_bridge():
    asyncio.run(asyncio.wait_for(session_with_bridge(), 30))


def test_write_tool_is_opt_in():
    from keys_midi.engine import Engine
    from keys_midi.server import make_mcp

    server = make_mcp(Engine(), True)
    tools = asyncio.run(server.list_tools())
    assert "select_sound" in {t.name for t in tools}
