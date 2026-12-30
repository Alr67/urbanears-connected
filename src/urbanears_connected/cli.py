"""Command line interface."""

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from typing import Any

from .client import DEFAULT_PIN, PLAYBACK, SpeakerError
from .diagnostics import diagnose
from .discovery import discover, find_speaker
from .privacy import redact


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print JSON")
    common.add_argument("--show-private", action="store_true", help="do not hide addresses and identifiers")
    one = argparse.ArgumentParser(add_help=False, parents=[common])
    one.add_argument(
        "-s", "--speaker", default=os.environ.get("URBANEARS_SPEAKER"), help="name or IP address"
    )

    parser = argparse.ArgumentParser(
        prog="urbanears",
        description="Control and diagnose Urbanears Baggen, Stammen, and Lotsen speakers.",
        epilog="Environment: URBANEARS_SPEAKER (default speaker), URBANEARS_PIN (default 1234).",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(name: str, text: str, parent: argparse.ArgumentParser = one) -> argparse.ArgumentParser:
        return commands.add_parser(name, help=text, description=text, parents=[parent])

    add("discover", "find speakers on the local network", common)
    add("status", "show what a speaker is doing")
    add("diagnose", "explain dropouts and crashes")
    add("power", "wake a speaker or send it to standby").add_argument("state", choices=["on", "off"])
    add("volume", "show or set the volume").add_argument(
        "level", nargs="?", help="a step such as 10, or a change such as +2 or -2"
    )
    add("mute", "mute or unmute").add_argument("state", nargs="?", choices=["on", "off"], default="on")
    add("source", "show or select the source").add_argument("name", nargs="?")
    for action in PLAYBACK:
        add(action, f"send '{action}'")
    equaliser = add("eq", "show or change the equaliser")
    equaliser.add_argument("preset", nargs="?")
    equaliser.add_argument("--bass", type=int)
    equaliser.add_argument("--treble", type=int)
    add("group", "show, join or leave the multiroom group (changes are experimental)").add_argument(
        "action", nargs="?", choices=["status", "join", "leave"], default="status"
    )
    add("get", "read one protocol node").add_argument("node")
    return parser


async def _run(args: argparse.Namespace) -> Any:
    if args.command == "discover":
        found = await discover()
        return [{"name": item.name, "model": item.model, "address": item.host} for item in found]

    pin = os.environ.get("URBANEARS_PIN", DEFAULT_PIN)
    async with await find_speaker(args.speaker, pin) as speaker:
        match args.command:
            case "status":
                return await speaker.status()
            case "diagnose":
                return await diagnose(speaker)
            case "power":
                return await speaker.set_power(args.state == "on")
            case "volume" if args.level is None:
                status = await speaker.status()
                return {key: status[key] for key in ("volume", "volume_max", "muted")}
            case "volume":
                if not re.fullmatch(r"[+-]?\d{1,3}", args.level):
                    raise SpeakerError("Volume must be a step such as 10, or a change such as +2 or -2")
                if args.level[0] in "+-":
                    return await speaker.change_volume(int(args.level))
                return await speaker.set_volume(int(args.level))
            case "mute":
                return await speaker.set_mute(args.state == "on")
            case "source" if args.name is None:
                current = (await speaker.status())["source"]
                return {"source": current, "available": await speaker.sources()}
            case "source":
                return await speaker.set_source(args.name)
            case "eq" if args.preset is None and args.bass is None and args.treble is None:
                status = await speaker.status()
                current = {key: status[key] for key in ("equaliser", "bass", "treble")}
                return current | {"available": await speaker.equalisers()}
            case "eq":
                return await speaker.set_equaliser(args.preset, args.bass, args.treble)
            case "group" if args.action == "status":
                return await speaker.group()
            case "group":
                return await speaker.set_grouped(args.action == "join")
            case "get":
                return await speaker.raw_get(args.node, show_private=args.show_private)
            case action:
                return await speaker.playback(action)


def _text(value: Any, indent: str = "") -> str:
    """Format a result for people."""
    if isinstance(value, dict):
        lines = []
        for key, item in value.items():
            label = f"{indent}{key.replace('_', ' ')}:"
            if isinstance(item, (dict, list)) and item:
                lines.append(f"{label}\n{_text(item, indent + '  ')}")
            else:
                lines.append(f"{label} {_text(item)}")
        return "\n".join(lines)
    if isinstance(value, list):
        if not value:
            return "none"
        return "\n".join(
            f"{indent}- {_text(item, indent + '  ').lstrip() if isinstance(item, dict) else item}"
            for item in value
        )
    if value is None or value == {}:
        return "-"
    return {True: "yes", False: "no"}[value] if isinstance(value, bool) else str(value)


def main(argv: list[str] | None = None) -> int:
    """Run a command and return the exit code."""
    args = _parser().parse_args(argv)
    logging.getLogger("afsapi").setLevel(logging.CRITICAL)  # its messages contain addresses
    clean = (lambda value: value) if args.show_private else redact
    try:
        result = clean(asyncio.run(_run(args)))
    except SpeakerError as err:
        print(f"Error: {clean(str(err))}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else _text(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
