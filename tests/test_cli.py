import asyncio
import json

import pytest

from urbanears_connected import FoundSpeaker, cli


@pytest.fixture
def run(server, capsys):
    async def run(*args, code=0):
        target = ["--speaker", f"127.0.0.1:{server.port}"]
        assert await asyncio.to_thread(cli.main, [*args, *target]) == code
        output = capsys.readouterr()
        return output.err if code else output.out

    return run


async def test_status(run, fake):
    assert "volume: 10" in await run("status")
    assert json.loads(await run("status", "--json"))["name"] == "Example & Speaker"
    assert fake.writes == []


async def test_changes(run, fake):
    await run("volume", "5")
    await run("volume", "+2")
    await run("volume", "-3")
    await run("mute")
    await run("mute", "off")
    await run("power", "on")
    await run("source", "bluetooth")
    await run("next")
    await run("eq", "--bass", "-2")
    await run("group", "join")
    assert [(node.split(".", 1)[1], value) for node, value in fake.writes] == [
        ("sys.audio.volume", "5"),
        ("sys.audio.volume", "7"),
        ("sys.audio.volume", "4"),
        ("sys.audio.mute", "1"),
        ("sys.audio.mute", "0"),
        ("sys.power", "1"),
        ("sys.mode", "4"),
        ("play.control", "3"),
        ("sys.audio.eqPreset", "0"),
        ("sys.audio.eqCustom.param0", "-2"),
        ("multiroom.singlegroup.state", "1"),
    ]


async def test_reads_do_not_write(run, fake):
    for command in ("volume", "source", "eq", "group", "diagnose"):
        await run(command)
    assert fake.writes == []


async def test_private_values(run):
    node = "netRemote.play.info.name"
    assert "Example Track" in await run("get", node)
    assert "[redacted]" in await run("get", "netRemote.sys.info.radioId")
    assert "02:00" in await run("get", "netRemote.sys.info.radioId", "--show-private")


async def test_errors(run):
    assert "Volume must be" in await run("volume", "loud", code=1)
    assert "between 0 and 32" in await run("volume", "50", code=1)


def test_discover_hides_addresses(monkeypatch, capsys):
    async def discover():
        return [FoundSpeaker("Studio", "Stammen L", "192.0.2.10")]

    monkeypatch.setattr(cli, "discover", discover)
    cli.main(["discover"])
    assert "192.0.2.10" not in capsys.readouterr().out
    cli.main(["discover", "--show-private"])
    assert "192.0.2.10" in capsys.readouterr().out
