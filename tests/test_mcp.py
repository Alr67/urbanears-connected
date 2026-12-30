"""Talk to the real server process over stdio."""

import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SOURCE = Path(__file__).parents[1] / "src"
READ_TOOLS = {"list_speakers", "get_status", "get_options", "get_group", "diagnose"}
WRITE_TOOLS = {
    "set_power",
    "set_volume",
    "set_mute",
    "set_source",
    "control_playback",
    "set_equaliser",
    "set_group_mode",
}


@pytest.fixture
def parameters(server):
    environment = {
        "PATH": os.environ["PATH"],
        "PYTHONPATH": str(SOURCE),
        "URBANEARS_SPEAKER": f"127.0.0.1:{server.port}",
    }
    return StdioServerParameters(
        command=sys.executable, args=["-m", "urbanears_connected.mcp_server"], env=environment
    )


async def test_stdio(parameters, fake):
    async with stdio_client(parameters) as streams, ClientSession(*streams) as session:
        started = await session.initialize()
        assert started.server_info.name == "urbanears-connected"

        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert set(tools) == READ_TOOLS | WRITE_TOOLS
        for name, tool in tools.items():
            assert tool.description
            assert tool.annotations.read_only_hint is (name in READ_TOOLS)

        status = await session.call_tool("get_status", {})
        assert not status.is_error
        assert status.structured_content["volume"] == 10
        assert fake.writes == []

        await session.call_tool("set_volume", {"level": 6})
        assert fake.writes == [("netRemote.sys.audio.volume", "6")]

        failed = await session.call_tool("set_volume", {"level": 60})
        assert failed.is_error
        assert "between 0 and 32" in failed.content[0].text


async def test_errors_hide_addresses(parameters, server):
    await server.close()
    async with stdio_client(parameters) as streams, ClientSession(*streams) as session:
        await session.initialize()
        failed = await session.call_tool("get_status", {})
        assert failed.is_error
        assert "127.0.0.1" not in failed.content[0].text
