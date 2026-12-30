"""Explain connection problems and crash reports in plain language.

Reports are untrusted and hold private data. They are read in memory with size
limits, never written to disk, and no log text is ever returned: only counts.
"""

import asyncio
import io
import re
import tarfile
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from .client import Speaker, SpeakerError

MAX_UNPACKED_BYTES = 32 * 1024 * 1024
MAX_MEMBER_BYTES = 4 * 1024 * 1024
MAX_MEMBERS = 200
WEAK_SIGNAL_DBM = -70
FLAPPING_COUNT = 10

ADVICE = {
    "wifi": (
        "Improve the Wi-Fi: move the speaker or an access point closer, use a fixed 2.4 GHz "
        "channel, and turn off band steering or automatic channel changes for this network."
    ),
    "address": "Reserve a fixed IP address for the speaker in the router (DHCP reservation).",
    "restart": (
        "Unplug the speaker for 30 seconds to clear its state. If crashes return, fix Wi-Fi problems first."
    ),
    "bluetooth": "Remove the speaker on the phone or computer, then pair it again.",
}


@dataclass(frozen=True)
class Signature:
    """A known log message and what it means."""

    code: str
    pattern: re.Pattern[str]
    meaning: str
    advice: str
    minimum: int = 1


SIGNATURES = (
    Signature(
        "network_reboot",
        re.compile(r"has detected network failure"),
        "The speaker lost the network and restarted itself on purpose.",
        "wifi",
    ),
    Signature(
        "wifi_flapping",
        re.compile(r"EVENT: Link lost"),
        "The Wi-Fi connection dropped again and again.",
        "wifi",
        FLAPPING_COUNT,
    ),
    Signature(
        "too_many_open_files",
        re.compile(r"Too many open files"),
        "The software ran out of file handles, so parts of it stopped working.",
        "restart",
    ),
    Signature(
        "watchdog",
        re.compile(r"has not checked in, sending SIGABRT"),
        "A part of the software froze and the built-in watchdog stopped it.",
        "restart",
    ),
    Signature(
        "bluetooth_gave_up",
        re.compile(r"fsbluetoothd.*Maximum number of retries was reached"),
        "The speaker stopped trying to reconnect to a paired Bluetooth device.",
        "bluetooth",
    ),
)
LOG_FILES = re.compile(r"dmesg|messages(\.\d)?|logcat\.log")


def _unpack(data: bytes) -> dict[str, str]:
    """Return the text files of a .tar.gz, by path without the leading folder."""
    unpacker = zlib.decompressobj(wbits=31)
    files: dict[str, str] = {}
    try:
        plain = unpacker.decompress(data, MAX_UNPACKED_BYTES)
        if unpacker.unconsumed_tail:
            raise SpeakerError("The report is larger than expected")
        with tarfile.open(fileobj=io.BytesIO(plain), mode="r:") as archive:
            for count, member in enumerate(archive):
                if count >= MAX_MEMBERS:
                    break
                if member.isfile() and (content := archive.extractfile(member)):
                    text = content.read(MAX_MEMBER_BYTES).decode("utf-8", "replace")
                    files[member.name.rsplit("/", 1)[-1]] = text
    except (zlib.error, tarfile.TarError, EOFError) as err:
        raise SpeakerError("The report is damaged") from err
    return files


def _wifi_has_no_address(ifconfig: str) -> bool:
    """Check only the Wi-Fi interface; the loopback one always has an address."""
    for block in re.split(r"\n(?=\S)", ifconfig):
        if block.startswith("mlan0"):
            return "inet addr" not in block
    return False


def _link_stats(text: str) -> dict[str, int]:
    """Read the useful numbers; the driver sometimes reports nonsense averages."""
    numbers = {
        name.strip(): int(value)
        for name, value in re.findall(r"^([^:\n]+):\s*(-?\d+)\s*$", text, re.MULTILINE)
    }
    result = {}
    if -100 <= (signal := numbers.get("Rx RSSI avg", 0)) < 0:
        result["average_signal_dbm"] = signal
    for source, target in (("Beacon count", "beacons_received"), ("Beacon missing", "beacons_missed")):
        if numbers.get(source, -1) >= 0:
            result[target] = numbers[source]
    return result


def analyse_report(data: bytes) -> dict[str, Any]:
    """Turn one crash report into findings, without quoting it."""
    files = _unpack(data)
    logs = [text for name, text in files.items() if LOG_FILES.fullmatch(name)]
    findings = []
    for signature in SIGNATURES:
        count = sum(len(signature.pattern.findall(text)) for text in logs)
        if count >= signature.minimum:
            findings.append(
                {
                    "code": signature.code,
                    "meaning": signature.meaning,
                    "count": count,
                    "advice": signature.advice,
                }
            )
    if _wifi_has_no_address(files.get("ifconfig", "")):
        findings.append(
            {
                "code": "no_ip_address",
                "meaning": "The speaker had no IP address when the report was made.",
                "count": 1,
                "advice": "address",
            }
        )
    return {"findings": findings, "link": _link_stats(files.get("link_stats", ""))}


async def diagnose(speaker: Speaker, max_reports: int = 5) -> dict[str, Any]:
    """Check signal, uptime and crash reports, and give advice."""
    status = await speaker.status()
    signal = await speaker.wifi_signal()
    uptime = await speaker.uptime()
    advice: set[str] = set()
    problems: list[str] = []
    if signal and signal["estimated_dbm"] <= WEAK_SIGNAL_DBM:
        problems.append("The Wi-Fi signal is weak right now.")
        advice.add("wifi")

    incidents = await speaker.incidents()
    reports = []
    for incident in incidents[:max_reports]:
        report: dict[str, Any] = {"time": _iso(incident.get("time"))}
        try:
            data = await speaker.download_incident(incident)
            report |= await asyncio.to_thread(analyse_report, data)
        except SpeakerError as err:
            report["error"] = str(err)
        for finding in report.get("findings", []):
            advice.add(finding.pop("advice"))
        reports.append(report)

    counts: dict[str, int] = {}
    for report in reports:
        for finding in report.get("findings", []):
            counts[finding["meaning"]] = counts.get(finding["meaning"], 0) + 1
    read = sum("error" not in report for report in reports)
    ranked = sorted(counts.items(), key=lambda item: item[1], reverse=True)
    problems += [f"{meaning} (in {count} of {read} reports)" for meaning, count in ranked]
    if len(reports) > read:
        problems.append(f"{len(reports) - read} crash report(s) could not be read.")
    if not problems:
        problems.append("No known problem found.")

    return {
        "name": status["name"],
        "model": status["model"],
        "firmware": status["firmware"],
        "wifi_signal": signal,
        "uptime_seconds": uptime,
        "last_start": _iso(datetime.now(UTC).timestamp() - uptime) if uptime is not None else None,
        "summary": problems,
        "advice": [text for key, text in ADVICE.items() if key in advice],
        "reports_stored": len(incidents),
        "reports": reports,
    }


def _iso(timestamp: float | None) -> str | None:
    if timestamp is None:
        return None
    moment = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=int(timestamp))
    return moment.isoformat().replace("+00:00", "Z")
