"""A small HTTP server that answers like a speaker. All values are invented."""

import io
import tarfile
from xml.sax.saxutils import escape

from aiohttp import web

REPORT_ID = "00000000-0000-4000-8000-000000000001"
REPORT_PATH = f"/fsir/{REPORT_ID}/{REPORT_ID}.tar.gz"
MODES = ("AUXIN", "Airplay", "Audsync", "Google Cast", "Bluetooth", "IR", "Spotify", "Standby")
SELECTABLE = {"AUXIN", "Bluetooth", "IR", "Spotify"}

IFCONFIG_OK = """lo        Link encap:Local Loopback
          inet addr:127.0.0.1  Mask:255.0.0.0

mlan0     Link encap:Ethernet  HWaddr 02:00:00:00:00:01
          inet addr:192.0.2.10  Bcast:192.0.2.255  Mask:255.255.255.0
"""
IFCONFIG_NO_ADDRESS = IFCONFIG_OK.replace(
    "          inet addr:192.0.2.10  Bcast:192.0.2.255  Mask:255.255.255.0\n", "          UP BROADCAST\n"
)
LINK_STATS = """Link Statistics:
Beacon count:     900
Beacon missing:   100
Beacon RSSI avg:  -22000
Rx RSSI avg:      -61
"""


def make_report(files: dict[str, str]) -> bytes:
    """Build a crash report archive."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, text in files.items():
            data = text.encode()
            member = tarfile.TarInfo(f"{REPORT_ID}/{name}")
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return buffer.getvalue()


BAD_REPORT = make_report(
    {
        "dmesg": "wlan: EVENT: Link lost (02:00:00:00:00:02)\n" * 40,
        "messages": "r2NetworkMonitor has detected network failure. System will reboot\n"
        "fswd: client <example> has not checked in, sending SIGABRT\n",
        "messages.0": "example: Too many open files\n"
        "fsbluetoothd: Maximum number of retries was reached for 02:00:00:00:00:03\n",
        "ifconfig": IFCONFIG_NO_ADDRESS,
        "marvell_stats/link_stats": LINK_STATS,
        "marvell_stats/info": 'essid="Example Network"\n',
    }
)


class FakeSpeaker:
    """Speaker state plus a log of every request."""

    def __init__(self) -> None:
        self.pin = "1234"
        self.requests: list[str] = []
        self.ignore_group_changes = False
        self.reports = {REPORT_PATH: BAD_REPORT}
        self.nodes: dict[str, tuple[str, object]] = {
            "netRemote.sys.info.friendlyName": ("c8_array", "Example & Speaker"),
            "netRemote.sys.info.modelName": ("c8_array", "Baggen"),
            "netRemote.sys.info.version": ("c8_array", "example-firmware_1.3.26-75"),
            "netRemote.sys.info.radioId": ("c8_array", "02:00:00:00:00:01"),
            "netRemote.sys.net.wlan.connectedSSID": ("array", "4578616d706c65"),
            "netRemote.sys.net.wlan.rssi": ("u8", 10),
            "netRemote.sys.power": ("u8", 1),
            "netRemote.sys.mode": ("u32", 6),
            "netRemote.sys.audio.volume": ("u8", 10),
            "netRemote.sys.caps.volumeSteps": ("u8", 33),
            "netRemote.sys.audio.mute": ("u8", 0),
            "netRemote.sys.audio.eqPreset": ("u8", 1),
            "netRemote.sys.audio.eqCustom.param0": ("s16", 0),
            "netRemote.sys.audio.eqCustom.param1": ("s16", 0),
            "netRemote.play.status": ("u8", 2),
            "netRemote.play.control": ("u8", 0),
            "netRemote.play.info.name": ("c8_array", "Example Track"),
            "netRemote.play.info.artist": ("c8_array", "Example Artist"),
            "netRemote.play.info.album": ("c8_array", ""),
            "netRemote.multiroom.group.state": ("u8", 0),
            "netRemote.multiroom.group.masterVolume": ("u8", 10),
        }
        self.lists: dict[str, list[dict[str, tuple[str, object]]]] = {
            "netRemote.sys.caps.validModes": [
                {
                    "id": ("c8_array", mode),
                    "label": ("c8_array", mode),
                    "selectable": ("u8", int(mode in SELECTABLE)),
                }
                for mode in MODES
            ],
            "netRemote.sys.caps.eqPresets": [
                {"label": ("c8_array", name)} for name in ("My EQ", "Normal", "Rock")
            ],
            "netRemote.sys.caps.eqBands": [
                {"label": ("c8_array", name), "min": ("s16", -6), "max": ("s16", 6)}
                for name in ("Bass", "Treble")
            ],
            "netRemote.multiroom.device.listAll": [
                {
                    "friendlyname": ("c8_array", "Second Example"),
                    "ipaddress": ("c8_array", "192.0.2.11"),
                    "grouprole": ("u8", 0),
                }
            ],
            "netremote.debug.incidentReport.list": [
                {
                    "uuid": ("c8_array", REPORT_ID),
                    "time": ("s32", 1700000000),
                    "path": ("c8_array", REPORT_PATH),
                }
            ],
        }

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/fsapi/GET/{node}", self._get)
        app.router.add_get("/fsapi/SET/{node}", self._set)
        app.router.add_get("/fsapi/LIST_GET_NEXT/{node}/{key}", self._list)
        app.router.add_get("/fsapi/{other}", self._other)
        app.router.add_get("/setup/eureka_info", self._eureka)
        app.router.add_get("/fsir/{folder}/{file}", self._report)
        return app

    @property
    def writes(self) -> list[tuple[str, str]]:
        """Return the SET requests as (node, value)."""
        result = []
        for line in self.requests:
            if line.startswith("SET "):
                _, node, value = line.split(" ", 2)
                result.append((node, value))
        return result

    def _check(self, request: web.Request) -> None:
        if request.query.get("pin") != self.pin:
            raise web.HTTPForbidden

    @staticmethod
    def _answer(status: str, body: str = "") -> web.Response:
        xml = f"<fsapiResponse><status>{status}</status>{body}</fsapiResponse>"
        return web.Response(text=xml, content_type="text/xml")

    async def _get(self, request: web.Request) -> web.Response:
        self._check(request)
        node = request.match_info["node"]
        self.requests.append(f"GET {node}")
        if node not in self.nodes:
            return self._answer("FS_NODE_DOES_NOT_EXIST")
        kind, value = self.nodes[node]
        return self._answer("FS_OK", f"<value><{kind}>{escape(str(value))}</{kind}></value>")

    async def _set(self, request: web.Request) -> web.Response:
        self._check(request)
        node, value = request.match_info["node"], request.query["value"]
        self.requests.append(f"SET {node} {value}")
        if node == "netRemote.multiroom.singlegroup.state":
            if not self.ignore_group_changes:
                self.nodes["netRemote.multiroom.group.state"] = ("u8", 2 if value == "1" else 0)
            return self._answer("FS_OK")
        if node not in self.nodes:
            return self._answer("FS_NODE_DOES_NOT_EXIST")
        self.nodes[node] = (self.nodes[node][0], value)
        return self._answer("FS_OK")

    async def _list(self, request: web.Request) -> web.Response:
        self._check(request)
        node = request.match_info["node"]
        self.requests.append(f"LIST {node}")
        if node not in self.lists:
            return self._answer("FS_NODE_DOES_NOT_EXIST")
        body = ""
        for key, item in enumerate(self.lists[node]):
            fields = "".join(
                f'<field name="{name}"><{kind}>{escape(str(value))}</{kind}></field>'
                for name, (kind, value) in item.items()
            )
            body += f'<item key="{key}">{fields}</item>'
        return self._answer("FS_OK", f"{body}<listend/>")

    async def _other(self, request: web.Request) -> web.Response:
        self.requests.append(request.match_info["other"])
        raise web.HTTPNotFound

    async def _eureka(self, request: web.Request) -> web.Response:
        return web.json_response({"device_info": {"uptime": 3600.5, "mac_address": "02:00:00:00:00:01"}})

    async def _report(self, request: web.Request) -> web.Response:
        if request.path not in self.reports:
            raise web.HTTPNotFound
        return web.Response(body=self.reports[request.path], content_type="application/gzip")
