import gzip
import json

import pytest
from fake_speaker import IFCONFIG_OK, REPORT_PATH, make_report

from urbanears_connected import SpeakerError, diagnose, diagnostics
from urbanears_connected.diagnostics import analyse_report


def codes(files):
    return [finding["code"] for finding in analyse_report(make_report(files))["findings"]]


async def test_diagnose(speaker, fake):
    result = await diagnose(speaker)
    assert result["uptime_seconds"] == 3600
    assert result["wifi_signal"] == {"percent": 10, "estimated_dbm": -74}
    assert result["summary"][0] == "The Wi-Fi signal is weak right now."
    report = result["reports"][0]
    assert report["time"] == "2023-11-14T22:13:20Z"
    assert {finding["code"]: finding["count"] for finding in report["findings"]} == {
        "network_reboot": 1,
        "wifi_flapping": 40,
        "too_many_open_files": 1,
        "watchdog": 1,
        "bluetooth_gave_up": 1,
        "no_ip_address": 1,
    }
    assert report["link"] == {
        "average_signal_dbm": -61,
        "beacons_received": 900,
        "beacons_missed": 100,
    }
    assert len(result["advice"]) == 4
    assert fake.writes == []


async def test_diagnose_returns_nothing_private(speaker):
    text = json.dumps(await diagnose(speaker))
    for private in ("02:00:00", "192.0.2", "Example Network", "4578616d", "/fsir/", "00000000-0000"):
        assert private not in text


async def test_healthy_speaker(speaker, fake):
    fake.nodes["netRemote.sys.net.wlan.rssi"] = ("u8", 60)
    fake.lists["netremote.debug.incidentReport.list"] = []
    result = await diagnose(speaker)
    assert result["summary"] == ["No known problem found."]
    assert result["advice"] == []


@pytest.mark.parametrize("body", [b"not an archive", gzip.compress(b"not a tar")])
async def test_unreadable_report_does_not_stop_the_diagnosis(speaker, fake, body):
    fake.reports[REPORT_PATH] = body
    result = await diagnose(speaker)
    assert "error" in result["reports"][0]
    assert any("could not be read" in line for line in result["summary"])


async def test_report_path_is_checked(speaker, fake):
    item = fake.lists["netremote.debug.incidentReport.list"][0]
    item["path"] = ("c8_array", "@192.0.2.99/other")
    assert "unexpected report path" in (await diagnose(speaker))["reports"][0]["error"]


def test_decompression_limit(monkeypatch):
    monkeypatch.setattr(diagnostics, "MAX_UNPACKED_BYTES", 1000)
    with pytest.raises(SpeakerError, match="larger than expected"):
        analyse_report(gzip.compress(b"\0" * 100_000))


def test_normal_logs_are_not_reported():
    assert codes({"dmesg": "wlan: EVENT: Link lost\n" * 2, "ifconfig": IFCONFIG_OK}) == []
    assert codes({"version.txt": "Too many open files"}) == []
