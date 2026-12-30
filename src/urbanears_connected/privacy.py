"""Remove addresses and identifiers from anything shown to a user or a model."""

import ipaddress
import re
from typing import Any

_UUID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.IGNORECASE)
_MAC = re.compile(
    r"(?<![0-9a-f:-])[0-9a-f]{2}(?:([:-])[0-9a-f]{2})(?:\1[0-9a-f]{2}){4}(?![0-9a-f:-])", re.IGNORECASE
)
_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
_IPV6 = re.compile(r"(?<![\w:])[0-9a-f]*:[0-9a-f:]*:[0-9a-f:.]*(?![\w:])", re.IGNORECASE)


def _ipv6(match: re.Match[str]) -> str:
    try:
        ipaddress.IPv6Address(match[0].rstrip("."))
    except ValueError:
        return match[0]  # for example a time such as 12:30:00
    return "[ip]"


def redact(value: Any) -> Any:
    """Return a copy of a string, list or dict with addresses replaced."""
    if isinstance(value, str):
        value = _UUID.sub("[id]", value)
        value = _MAC.sub("[mac]", value)
        value = _IPV4.sub("[ip]", value)
        return _IPV6.sub(_ipv6, value)
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    return value
