import socket

import pytest
from zeroconf.asyncio import AsyncServiceInfo

from urbanears_connected import FoundSpeaker, SpeakerError, discovery
from urbanears_connected.discovery import SERVICE, _from_info, find_speaker


def info(name, model, address="192.0.2.10"):
    return AsyncServiceInfo(
        SERVICE,
        f"example.{SERVICE}",
        addresses=[socket.inet_aton(address)],
        port=8009,
        properties={"fn": name, "md": model},
    )


def test_only_supported_models_are_kept():
    assert _from_info(info("Studio", "Stammen L")) == FoundSpeaker("Studio", "Stammen L", "192.0.2.10")
    assert _from_info(info("Kitchen", "Lotsen")) == FoundSpeaker("Kitchen", "Lotsen", "192.0.2.10")
    assert _from_info(info("TV", "Example TV")) is None


@pytest.fixture
def network(monkeypatch):
    found = [
        FoundSpeaker("Studio", "Stammen L", "192.0.2.10"),
        FoundSpeaker("Den", "Baggen XL", "192.0.2.11"),
    ]

    async def discover():
        return found

    monkeypatch.setattr(discovery, "discover", discover)
    return found


async def test_find_by_name(network):
    async with await find_speaker("studio") as speaker:
        assert speaker._web == "http://192.0.2.10:80"


async def test_find_needs_one_match(network):
    with pytest.raises(SpeakerError, match="Several"):
        await find_speaker()
    with pytest.raises(SpeakerError, match="No speaker named 'Attic'"):
        await find_speaker("Attic")
    network.clear()
    with pytest.raises(SpeakerError, match="No speaker found"):
        await find_speaker()
