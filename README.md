# urbanears-connected

Control and diagnose Urbanears **Baggen**, **Stammen**, and **Lotsen** Wi-Fi speakers ("Connected" series), from a
command line and from Claude. Everything runs on your own network. No account, cloud or official app is needed.

> Unofficial community project. Not affiliated with or endorsed by Urbanears, its owners, Frontier Smart
> Technologies, Google or Anthropic. Product names belong to their owners.

## What works

| | Command line | Claude (MCP tool) |
| --- | --- | --- |
| Find speakers | `discover` | `list_speakers` |
| Current state | `status` | `get_status` |
| Dropouts and crashes in plain language | `diagnose` | `diagnose` |
| Standby | `power on\|off` | `set_power` |
| Volume and mute | `volume`, `mute` | `set_volume`, `set_mute` |
| Source (AUX, Bluetooth, radio, Spotify) | `source` | `get_options`, `set_source` |
| Playback | `play`, `pause`, `stop`, `next`, `prev` | `control_playback` |
| Equaliser, bass, treble | `eq` | `get_options`, `set_equaliser` |
| Multiroom group (joining and leaving is experimental) | `group` | `get_group`, `set_group_mode` |

Tested models: Baggen and Stammen with firmware 1.3.26 (Lotsen uses the same platform and is included in
discovery, untested). **Reading was tested on real speakers. Commands
that change something were only tested against a simulated speaker so far**; reports are welcome.

AirPlay and Google Cast cannot be selected as a source: start them from the phone or computer that plays.

## Install

Python 3.11 or newer is needed. The package is not on PyPI. From a copy of this folder, with
[uv](https://docs.astral.sh/uv/):

```sh
uv tool install "/path/to/urbanears-connected[mcp]"
```

or with pip, in a virtual environment:

```sh
pip install "/path/to/urbanears-connected[mcp]"
```

Leave out `[mcp]` if you only want the command line.

## Command line

```sh
urbanears discover
urbanears status --speaker "Studio"
urbanears volume 10 --speaker 192.0.2.10
urbanears volume +2
urbanears source bluetooth
urbanears eq Rock
urbanears eq --bass 2 --treble -1
urbanears diagnose
urbanears status --json
```

`--speaker` takes the speaker's name or its IP address. You can leave it out if there is only one speaker.

| Environment variable | Meaning |
| --- | --- |
| `URBANEARS_SPEAKER` | default speaker, by name or IP address |
| `URBANEARS_PIN` | PIN of the speaker, `1234` from the factory |

Volume is counted in the speaker's own steps (0 to 32), not in percent.

`urbanears get NODE` reads one protocol node, see [docs/protocol.md](docs/protocol.md). There is no command to
write an arbitrary node, on purpose.

## Claude Code

```sh
claude mcp add urbanears -- urbanears-mcp
```

With a fixed speaker:

```sh
claude mcp add urbanears --env URBANEARS_SPEAKER=192.0.2.10 -- urbanears-mcp
```

Then ask, for example: *"Why does my studio speaker keep dropping out?"*

## Claude Desktop

Open *Settings → Developer → Edit Config* and add:

```json
{
  "mcpServers": {
    "urbanears": {
      "command": "/full/path/to/urbanears-mcp",
      "env": { "URBANEARS_SPEAKER": "192.0.2.10" }
    }
  }
}
```

`which urbanears-mcp` prints the full path. `env` is optional. Restart Claude Desktop afterwards.

Tools that only read are marked as read-only, so Claude can ask before it changes something.

## Diagnosis

`diagnose` checks the Wi-Fi signal and uptime and reads the crash reports that the speaker stores (up to five).
It recognises:

- a restart because the network was lost
- a Wi-Fi connection that keeps dropping
- no IP address
- too many open files
- frozen software that the watchdog stopped
- Bluetooth that gave up reconnecting

It searches for known messages and counts them. The conclusions are likely causes, not proof.

## Safety and privacy

- **Keep the speaker on a trusted network.** It uses plain HTTP and a PIN that is the same on every speaker, so
  anyone on the network can control it. Never forward its ports to the internet.
- Output hides IP addresses, MAC addresses, network names and identifiers. In the command line,
  `--show-private` turns this off. The MCP server has no such switch. Speaker names and track titles are shown.
- Crash reports hold private data. They are read in memory, never saved, and never quoted.
- Factory reset, Wi-Fi setup, firmware updates and debug settings are left out on purpose.
- Speakers are only contacted at private IPv4 addresses.

## Library

```python
import asyncio
from urbanears_connected import Speaker, diagnose


async def main():
    async with Speaker("192.0.2.10") as speaker:
        print(await speaker.status())
        print((await diagnose(speaker))["summary"])


asyncio.run(main())
```

## Development

```sh
pip install -e ".[dev]"
pytest
```

The tests use a simulated speaker and never contact a real one.

## Related projects

- [afsapi](https://github.com/wlcrs/python-afsapi) (Apache-2.0): the Frontier Silicon protocol library used here
- [Home Assistant: Frontier Silicon](https://www.home-assistant.io/integrations/frontier_silicon)

## Licence

[MIT](LICENSE)
