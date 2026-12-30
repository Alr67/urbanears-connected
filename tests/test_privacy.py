import pytest

from urbanears_connected.privacy import redact


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("from 192.0.2.10:80 to", "from [ip]:80 to"),
        ("mac 02:00:00:aa:bb:01.", "mac [mac]."),
        ("mac 02-00-00-AA-BB-01", "mac [mac]"),
        ("id 00000000-0000-4000-8000-000000000001", "id [id]"),
        ("host 2001:db8::1 down", "host [ip] down"),
        ("at 12:30:00", "at 12:30:00"),
        ("2023-11-14T22:13:20Z", "2023-11-14T22:13:20Z"),
        ("firmware_1.3.26-75", "firmware_1.3.26-75"),
    ],
)
def test_text(text, expected):
    assert redact(text) == expected


def test_nested():
    assert redact({"a": ["192.0.2.1", 5, None]}) == {"a": ["[ip]", 5, None]}
