import asyncio

import pytest
from aiohttp import web

from urbanears_connected import Speaker, SpeakerError
from urbanears_connected.client import parse_address


async def test_status(speaker, fake):
    status = await speaker.status()
    assert status["name"] == "Example & Speaker"
    assert status["model"] == "Baggen"
    assert (status["power"], status["source"], status["playback"]) == ("on", "Spotify", "playing")
    assert (status["volume"], status["volume_max"], status["muted"]) == (10, 32, False)
    assert (status["equaliser"], status["group"], status["album"]) == ("Normal", "solo", None)
    assert fake.writes == []


async def test_volume_limits_and_steps(speaker, fake):
    assert await speaker.set_volume(12) == {"volume": 12, "volume_max": 32}
    assert (await speaker.change_volume(-2))["volume"] == 10
    assert (await speaker.change_volume(99))["volume"] == 32
    for level in (-1, 33):
        with pytest.raises(SpeakerError, match="between 0 and 32"):
            await speaker.set_volume(level)
    assert [value for _, value in fake.writes] == ["12", "10", "32"]


async def test_mute_and_power(speaker, fake):
    assert await speaker.set_mute(True) == {"muted": True}
    await speaker.set_power(False)
    assert fake.writes == [("netRemote.sys.audio.mute", "1"), ("netRemote.sys.power", "0")]


async def test_source_wakes_the_speaker(speaker, fake):
    fake.nodes["netRemote.sys.power"] = ("u8", 0)
    assert await speaker.set_source("aux") == {"requested": "AUXIN"}
    assert fake.writes == [("netRemote.sys.power", "1"), ("netRemote.sys.mode", "0")]


@pytest.mark.parametrize("source", ["Airplay", "Standby", "Tape"])
async def test_source_that_cannot_be_selected(speaker, fake, source):
    with pytest.raises(SpeakerError, match="AUXIN, Bluetooth, IR, Spotify"):
        await speaker.set_source(source)
    assert fake.writes == []


@pytest.mark.parametrize(
    ("action", "value"), [("stop", "0"), ("play", "1"), ("pause", "2"), ("next", "3"), ("prev", "4")]
)
async def test_playback(speaker, fake, action, value):
    await speaker.playback(action)
    assert fake.writes == [("netRemote.play.control", value)]


async def test_equaliser(speaker, fake):
    assert (await speaker.set_equaliser("rock"))["equaliser"] == "Rock"
    result = await speaker.set_equaliser(bass=3, treble=-2)
    assert result == {"equaliser": "My EQ", "bass": 3, "treble": -2}
    before = list(fake.writes)
    with pytest.raises(SpeakerError, match="between -6 and 6"):
        await speaker.set_equaliser(bass=7)
    with pytest.raises(SpeakerError, match="only work with"):
        await speaker.set_equaliser("Rock", bass=1)
    assert fake.writes == before


async def test_group(speaker, fake):
    assert (await speaker.group())["other_speakers"] == [{"name": "Second Example", "role": "solo"}]
    assert (await speaker.set_grouped(True, wait=1))["role"] == "leader"
    await speaker.set_grouped(True, wait=1)  # already grouped: nothing to send
    assert (await speaker.set_grouped(False, wait=1))["role"] == "solo"
    assert [value for _, value in fake.writes] == ["1", "0"]


async def test_group_change_without_effect_is_reported(speaker, fake):
    fake.ignore_group_changes = True
    with pytest.raises(SpeakerError, match="did not change"):
        await speaker.set_grouped(True, wait=0.5)


async def test_raw_get(speaker):
    assert (await speaker.raw_get("netRemote.sys.audio.volume"))["value"] == "10"
    ssid = "netRemote.sys.net.wlan.connectedSSID"
    assert (await speaker.raw_get(ssid))["value"] == "[redacted]"
    assert (await speaker.raw_get(ssid, show_private=True))["value"] == "4578616d706c65"


@pytest.mark.parametrize(
    "node", ["../SET/netRemote.sys.power", "netRemote.sys.power?value=1", "power", "netRemote.sys.wlan.key"]
)
async def test_raw_get_refuses(speaker, fake, node):
    with pytest.raises(SpeakerError):
        await speaker.raw_get(node)
    assert fake.requests == []


async def test_wrong_pin(server):
    async with Speaker("127.0.0.1", "0000", port=server.port) as speaker:
        with pytest.raises(SpeakerError, match="PIN"):
            await speaker.status()


async def test_no_session_is_taken_over(speaker, fake, monkeypatch):
    def not_found(request):
        raise web.HTTPNotFound

    monkeypatch.setattr(fake, "_check", not_found)
    with pytest.raises(SpeakerError, match="usable answer"):
        await speaker.status()
    assert "CREATE_SESSION" not in fake.requests


async def test_unreachable_and_garbage():
    async def garbage(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\n<x>")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(garbage, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with Speaker("127.0.0.1", port=port) as speaker:
        with pytest.raises(SpeakerError, match="Unexpected answer"):
            await speaker.status()
    server.close()
    await server.wait_closed()
    async with Speaker("127.0.0.1", port=port) as speaker:
        with pytest.raises(SpeakerError, match="connect"):
            await speaker.status()


def test_parse_address():
    assert parse_address("192.0.2.10") == ("192.0.2.10", 80)
    assert parse_address("192.0.2.10:8080") == ("192.0.2.10", 8080)
    assert parse_address("Studio") is None
    with pytest.raises(SpeakerError, match="private"):
        parse_address("8.8.8.8")
