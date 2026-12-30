"""Async client for one speaker.

`afsapi` provides the Frontier Silicon protocol. This module adds what these
speakers need on top: name-based choices, group state, uptime, crash reports.
"""

import asyncio
import ipaddress
import json
import re
from typing import Any, Self
from xml.etree.ElementTree import ParseError

import aiohttp
from afsapi import (
    AFSAPI,
    Endpoint,
    FSApiError,
    FSConnectionError,
    ListEndpoint,
    Nodes,
    PlayControl,
    PlayState,
)
from defusedxml import DefusedXmlException

DEFAULT_PIN = "1234"
CAST_PORT = 8008
MAX_REPORT_BYTES = 8 * 1024 * 1024
MAX_JSON_BYTES = 256 * 1024

MODEL_NAME = Endpoint[str]("netRemote.sys.info.modelName", "c8_array")
EQ_BANDS = ListEndpoint[dict]("netRemote.sys.caps.eqBands")
GROUP_STATE = Endpoint[int]("netRemote.multiroom.group.state", "u8")
GROUP_VOLUME = Endpoint[int]("netRemote.multiroom.group.masterVolume", "u8")
GROUP_SWITCH = Endpoint[int]("netRemote.multiroom.singlegroup.state", "u8")
GROUP_DEVICES = ListEndpoint[dict]("netRemote.multiroom.device.listAll")
INCIDENTS = ListEndpoint[dict]("netremote.debug.incidentReport.list")

GROUP_ROLES = {0: "solo", 1: "member", 2: "leader"}
SOURCE_ALIASES = {"aux": "auxin", "radio": "ir", "internet radio": "ir"}
PLAYBACK = {
    "play": PlayControl.PLAY,
    "pause": PlayControl.PAUSE,
    "stop": PlayControl.STOP,
    "next": PlayControl.NEXT,
    "prev": PlayControl.PREV,
}
CUSTOM_EQ = "My EQ"

_NODE = re.compile(r"netremote(\.[a-z0-9_]+)+", re.IGNORECASE)
_SECRET_NODE = re.compile(r"key|pass|psk|secret|pin\b", re.IGNORECASE)
_PRIVATE_NODE = re.compile(r"ssid|mac|radioid|address|udn|serial|dns|gateway|\.id\b", re.IGNORECASE)
_REPORT_PATH = re.compile(r"/fsir/[\w-]+/[\w-]+\.tar\.gz")


class SpeakerError(Exception):
    """A problem that can be explained to the user."""


class _Api(AFSAPI):
    """afsapi without its automatic session takeover.

    After a timeout afsapi asks for a new session, which can end the session of
    another app. These speakers answer without a session, so a read stays a read.
    """

    async def _create_session(self) -> str | None:
        raise FSConnectionError("The speaker did not give a usable answer (timeout or HTTP 404)")


def parse_address(address: str) -> tuple[str, int] | None:
    """Split "IP" or "IP:port"; None if it is not an address on a local network."""
    host, _, port = address.partition(":")
    try:
        ip = ipaddress.IPv4Address(host)
        number = int(port) if port else 80
    except ValueError:
        return None
    if not ip.is_private or ip.is_link_local or ip.is_unspecified or not 0 < number < 65536:
        raise SpeakerError("Only speakers on a private local network are supported")
    return host, number


def _pick(wanted: str, options: dict[str, Any], what: str) -> Any:
    """Look up a name, ignoring case."""
    for name, value in options.items():
        if name.casefold() == wanted.strip().casefold():
            return value
    raise SpeakerError(f"Unknown {what} '{wanted}'. Choose one of: {', '.join(options)}")


class Speaker:
    """One speaker. Use it as an async context manager."""

    def __init__(
        self,
        host: str,
        pin: str = DEFAULT_PIN,
        *,
        port: int = 80,
        cast_port: int = CAST_PORT,
        timeout: int = 10,
    ) -> None:
        self._web = f"http://{host}:{port}"
        self._cast = f"http://{host}:{cast_port}"
        self._api = _Api(f"{self._web}/fsapi", pin, timeout)
        self._timeout = timeout

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._api.close()

    # Protocol access with one error type

    async def _run(self, call: Any) -> Any:
        try:
            return await call
        except FSApiError as err:
            raise SpeakerError(str(err)) from err
        except (TimeoutError, aiohttp.ClientError):
            lost = FSConnectionError("The connection was lost while reading the answer")
            raise SpeakerError(str(lost)) from lost
        except (ParseError, DefusedXmlException, ValueError, KeyError) as err:
            raise SpeakerError(f"Unexpected answer from the speaker ({type(err).__name__})") from err

    async def _optional(self, call: Any) -> Any:
        """Like _run, but None if the speaker is reachable and has no value."""
        try:
            return await self._run(call)
        except SpeakerError as err:
            if isinstance(err.__cause__, FSConnectionError):
                raise
            return None

    async def raw_get(self, node: str, *, show_private: bool = False) -> dict[str, Any]:
        """Read any scalar node. There is deliberately no counterpart for writing."""
        if not _NODE.fullmatch(node):
            raise SpeakerError("A node looks like netRemote.sys.audio.volume")
        if _SECRET_NODE.search(node):
            raise SpeakerError("Nodes that may hold passwords or keys are not read")
        root = await self._run(self._api.handle_get(node))
        value = root.find("value")
        typed = value[0] if value is not None and len(value) else None
        text = typed.text if typed is not None else None
        if text and _PRIVATE_NODE.search(node) and not show_private:
            text = "[redacted]"
        return {"node": node, "type": typed.tag if typed is not None else None, "value": text}

    # Reading

    async def status(self) -> dict[str, Any]:
        """Return what the speaker is doing now."""
        api = self._api
        name = await self._run(api.get_friendly_name())
        power = await self._run(api.get_power())
        play = await self._optional(api.get(Nodes.status))
        mode = await self._optional(api.get_mode())
        equaliser = await self._optional(api.get_eq_preset())
        steps = await self._optional(api.get_volume_steps())
        return {
            "name": name,
            "model": await self._optional(api.get(MODEL_NAME)),
            "firmware": await self._optional(api.get_version()),
            "power": "on" if power else "standby",
            "source": mode.id if mode else None,
            "volume": await self._optional(api.get_volume()),
            "volume_max": steps - 1 if steps else None,
            "muted": await self._optional(api.get_mute()),
            "playback": PlayState(play).name.lower() if play in set(PlayState) else None,
            "title": await self._optional(api.get_play_name()),
            "artist": await self._optional(api.get_play_artist()),
            "album": await self._optional(api.get_play_album()),
            "equaliser": equaliser.label if equaliser else None,
            "bass": await self._optional(api.get_bass()),
            "treble": await self._optional(api.get_treble()),
            "group": GROUP_ROLES.get(await self._optional(api.get(GROUP_STATE))),
        }

    async def sources(self) -> list[str]:
        """Return the sources that can be selected remotely."""
        return [mode.id for mode in await self._run(self._api.get_modes()) if mode.selectable]

    async def equalisers(self) -> list[str]:
        """Return the names of the equaliser presets."""
        return [item.label for item in await self._run(self._api.get_equalisers())]

    async def group(self) -> dict[str, Any]:
        """Return the multiroom role and the other speakers this one can see."""
        role = await self._run(self._api.get(GROUP_STATE))
        devices = await self._run(self._api.get(GROUP_DEVICES))
        return {
            "role": GROUP_ROLES.get(role, "unknown"),
            "group_volume": await self._optional(self._api.get(GROUP_VOLUME)),
            "other_speakers": [
                {
                    "name": item.get("friendlyname"),
                    "role": GROUP_ROLES.get(item.get("grouprole"), "unknown"),
                }
                for _, item in devices
            ],
        }

    async def wifi_signal(self) -> dict[str, int] | None:
        """Return the signal as a percentage and as an estimate in dBm."""
        percent = await self._optional(self._api.get(Nodes.rssi))
        if percent is None:
            return None
        # Scale used by afsapi: 0 % is -80 dBm, 100 % is -20 dBm.
        return {"percent": percent, "estimated_dbm": round(percent * 0.6 - 80)}

    async def uptime(self) -> int | None:
        """Return the seconds since the last start, if the Cast service tells."""
        try:
            url = f"{self._cast}/setup/eureka_info?params=device_info"
            data = json.loads(await self._download(url, MAX_JSON_BYTES))
            return int(data["device_info"]["uptime"])
        except (SpeakerError, ValueError, KeyError, TypeError):
            return None

    # Changing

    async def set_power(self, on: bool) -> dict[str, Any]:
        """Wake the speaker or send it to standby."""
        await self._run(self._api.set_power(on))
        return {"requested": "on" if on else "standby"}

    async def set_volume(self, level: int) -> dict[str, Any]:
        """Set the volume in the speaker's own steps, starting at 0."""
        highest = (await self._run(self._api.get_volume_steps()) or 1) - 1
        if not 0 <= level <= highest:
            raise SpeakerError(f"Volume must be between 0 and {highest}")
        await self._run(self._api.set_volume(level))
        return {"volume": await self._run(self._api.get_volume()), "volume_max": highest}

    async def change_volume(self, difference: int) -> dict[str, Any]:
        """Make the speaker louder or quieter, stopping at the limits."""
        highest = (await self._run(self._api.get_volume_steps()) or 1) - 1
        current = await self._run(self._api.get_volume()) or 0
        return await self.set_volume(max(0, min(highest, current + difference)))

    async def set_mute(self, muted: bool) -> dict[str, Any]:
        """Mute or unmute."""
        await self._run(self._api.set_mute(muted))
        return {"muted": await self._run(self._api.get_mute())}

    async def set_source(self, source: str) -> dict[str, Any]:
        """Select a source; this also wakes the speaker."""
        modes = {mode.id: mode for mode in await self._run(self._api.get_modes()) if mode.selectable}
        wanted = SOURCE_ALIASES.get(source.strip().casefold(), source)
        mode = _pick(wanted, modes, "source")
        if not await self._run(self._api.get_power()):
            await self._run(self._api.set_power(True))
        await self._run(self._api.set_mode(mode))
        return {"requested": mode.id}

    async def playback(self, action: str) -> dict[str, Any]:
        """Send play, pause, stop, next or prev."""
        await self._run(self._api.play_control(_pick(action, PLAYBACK, "action")))
        return {"requested": action}

    async def set_equaliser(
        self, preset: str | None = None, bass: int | None = None, treble: int | None = None
    ) -> dict[str, Any]:
        """Select a preset, or set bass and treble, which belong to "My EQ"."""
        if preset is None and bass is None and treble is None:
            raise SpeakerError("Give a preset, bass or treble")
        presets = {item.label: item for item in await self._run(self._api.get_equalisers())}
        custom = bass is not None or treble is not None
        chosen = _pick(preset or CUSTOM_EQ, presets, "equaliser preset")
        if custom and chosen.label != CUSTOM_EQ:
            raise SpeakerError(f"Bass and treble only work with the preset '{CUSTOM_EQ}'")
        if custom:
            await self._check_bands({"Bass": bass, "Treble": treble})
        await self._run(self._api.set_eq_preset(chosen))
        if bass is not None:
            await self._run(self._api.set_bass(bass))
        if treble is not None:
            await self._run(self._api.set_treble(treble))
        return {
            "equaliser": (await self._run(self._api.get_eq_preset())).label,
            "bass": await self._run(self._api.get_bass()),
            "treble": await self._run(self._api.get_treble()),
        }

    async def _check_bands(self, wanted: dict[str, int | None]) -> None:
        bands = {item.get("label"): item for _, item in await self._run(self._api.get(EQ_BANDS))}
        for label, value in wanted.items():
            band = bands.get(label, {})
            low, high = band.get("min", -6), band.get("max", 6)
            if value is not None and not low <= value <= high:
                raise SpeakerError(f"{label} must be between {low} and {high}")

    async def set_grouped(self, grouped: bool, *, wait: float = 5) -> dict[str, Any]:
        """Join or leave the network's one multiroom group (experimental)."""
        if (await self._run(self._api.get(GROUP_STATE)) != 0) != grouped:
            await self._run(self._api.set(GROUP_SWITCH, int(grouped)))
            for _ in range(max(1, int(wait / 0.5))):
                if (await self._run(self._api.get(GROUP_STATE)) != 0) == grouped:
                    break
                await asyncio.sleep(0.5)
            else:
                raise SpeakerError("The speaker accepted the request but its group role did not change")
        return await self.group()

    # Crash reports

    async def incidents(self) -> list[dict[str, Any]]:
        """Return the stored crash reports, newest first."""
        items = [item for _, item in await self._optional(self._api.get(INCIDENTS)) or []]
        return sorted(items, key=lambda item: item.get("time") or 0, reverse=True)

    async def download_incident(self, incident: dict[str, Any]) -> bytes:
        """Return the compressed report. It holds private data: do not store it."""
        path = str(incident.get("path") or "")
        if not _REPORT_PATH.fullmatch(path):
            raise SpeakerError("The speaker gave an unexpected report path")
        return await self._download(f"{self._web}{path}", MAX_REPORT_BYTES)

    async def _download(self, url: str, limit: int) -> bytes:
        """Fetch a file into memory, without redirects and up to a size limit."""
        timeout = aiohttp.ClientTimeout(total=60, sock_connect=self._timeout, sock_read=self._timeout)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.get(url, allow_redirects=False) as response,
            ):
                if response.status != 200:
                    raise SpeakerError(f"Download failed with HTTP status {response.status}")
                data = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    data += chunk
                    if len(data) > limit:
                        raise SpeakerError("Download is larger than expected")
                return bytes(data)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SpeakerError("Download failed: the connection was lost or too slow") from err
