"""Find speakers through mDNS. Only announcements are read; no speaker is probed."""

import asyncio
from dataclasses import dataclass

from zeroconf import IPVersion, ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

from .client import DEFAULT_PIN, Speaker, SpeakerError, parse_address

SERVICE = "_googlecast._tcp.local."
MODELS = ("baggen", "stammen", "lotsen")


@dataclass(frozen=True)
class FoundSpeaker:
    """A speaker that announced itself."""

    name: str
    model: str
    host: str


def _from_info(info: AsyncServiceInfo) -> FoundSpeaker | None:
    text = {key: value or "" for key, value in info.decoded_properties.items()}
    addresses = info.parsed_addresses(IPVersion.V4Only)
    model = text.get("md", "")
    if not addresses or not model.casefold().startswith(MODELS):
        return None
    return FoundSpeaker(text.get("fn") or model, model, addresses[0])


async def discover(timeout: float = 4, zeroconf: AsyncZeroconf | None = None) -> list[FoundSpeaker]:
    """Listen for announcements and return the supported speakers, sorted by name."""
    names: set[str] = set()

    def changed(state_change: ServiceStateChange, name: str, **_: object) -> None:
        if state_change is ServiceStateChange.Added:
            names.add(name)

    own = zeroconf or AsyncZeroconf(ip_version=IPVersion.V4Only)
    try:
        browser = AsyncServiceBrowser(own.zeroconf, SERVICE, handlers=[changed])
        await asyncio.sleep(timeout)
        await browser.async_cancel()
        infos = [AsyncServiceInfo(SERVICE, name) for name in names]
        await asyncio.gather(*(info.async_request(own.zeroconf, 2000) for info in infos))
    finally:
        if zeroconf is None:
            await own.async_close()
    found = {speaker for info in infos if (speaker := _from_info(info))}
    return sorted(found, key=lambda speaker: (speaker.name.casefold(), speaker.host))


async def find_speaker(target: str | None = None, pin: str = DEFAULT_PIN) -> Speaker:
    """Return a client for an IP address, a speaker name, or the only speaker."""
    if target and (address := parse_address(target)):
        return Speaker(address[0], pin, port=address[1])
    found = await discover()
    if target:
        matches = [item for item in found if item.name.casefold() == target.strip().casefold()]
    else:
        matches = found
    if len(matches) == 1:
        return Speaker(matches[0].host, pin)
    if not found:
        raise SpeakerError("No speaker found. Check the network, or give the speaker's IP address")
    names = ", ".join(item.name for item in found)
    if not matches:
        raise SpeakerError(f"No speaker named '{target}'. Found: {names}")
    raise SpeakerError(f"Several speakers match. Give an exact name or an IP address. Found: {names}")
