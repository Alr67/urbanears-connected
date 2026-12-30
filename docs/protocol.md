# Protocol notes

What Baggen, Stammen, and Lotsen speakers with firmware 1.3.26 answer on the local network. They use a Frontier Silicon
FS5332 module and its HTTP interface, FSAPI. All addresses and values below are examples.

## Discovery

- mDNS `_googlecast._tcp`: TXT `md` is `Baggen XL`, `Stammen L`, or `Lotsen*`, `fn` is the speaker's name.
- `http://192.0.2.10/device` returns XML with the name, the firmware version and the API address.
- `http://192.0.2.10/dd.xml` is the UPnP description.

## Requests

Plain HTTP `GET` on port 80 (8080 also works), always with the PIN. The factory PIN is `1234`.

| Operation | Path |
| --- | --- |
| Read | `/fsapi/GET/<node>?pin=1234` |
| Write | `/fsapi/SET/<node>?pin=1234&value=<value>` |
| Read a list | `/fsapi/LIST_GET_NEXT/<node>/<start key>?pin=1234&maxItems=<n>` |
| Several at once | `/fsapi/GET_MULTIPLE`, `/fsapi/SET_MULTIPLE` with repeated `node=` (and `value=`) |
| Session | `/fsapi/CREATE_SESSION?pin=1234` |
| Wait for changes | `/fsapi/GET_NOTIFIES?pin=1234&sid=<session>` |

The first start key of a list is `-1`. This project uses only the first three operations: the speakers do not
need a session for them, and creating one can end the session of another app.

```xml
<fsapiResponse><status>FS_OK</status><value><u8>10</u8></value></fsapiResponse>
```

```xml
<fsapiResponse><status>FS_OK</status>
  <item key="0"><field name="label"><c8_array>My EQ</c8_array></field></item>
  <listend/>
</fsapiResponse>
```

Value types: `u8`, `u16`, `u32`, `s8`, `s16`, `s32`, `e8`, `c8_array` (text) and `array` (hexadecimal bytes).

| Status | Meaning |
| --- | --- |
| `FS_OK` | done |
| `FS_FAIL` | refused, for example a value out of range |
| `FS_NODE_DOES_NOT_EXIST` | unknown node |
| `FS_NODE_BLOCKED` | not available in the current state |

## Nodes

All start with `netRemote.`.

| Node | Content |
| --- | --- |
| `sys.info.friendlyName`, `.modelName`, `.version` | name, model, firmware |
| `sys.power` | 0 standby, 1 on |
| `sys.mode` | key of the source in `sys.caps.validModes` |
| `sys.caps.validModes` (list) | `AUXIN`, `Airplay`, `Audsync`, `Google Cast`, `Bluetooth`, `IR` (radio), `Spotify`, `Standby`; `selectable` tells which can be set |
| `sys.audio.volume` | 0 to `sys.caps.volumeSteps` − 1; there are 33 steps |
| `sys.audio.mute` | 0 or 1 |
| `sys.audio.eqPreset` | key in `sys.caps.eqPresets` |
| `sys.caps.eqPresets` (list) | `My EQ`, `Normal`, `Flat`, `Jazz`, `Rock`, `Movie`, `Classic`, `Pop`, `News` |
| `sys.caps.eqBands` (list) | bass and treble, both −6 to 6 |
| `sys.audio.eqCustom.param0`, `.param1` | bass, treble; they belong to `My EQ` |
| `play.status` | 0 idle, 1 buffering, 2 playing, 3 paused, 4 rebuffering, 5 error, 6 stopped |
| `play.control` | 0 stop, 1 play, 2 pause, 3 next, 4 previous |
| `play.caps` | bit mask of the possible commands; 0 in standby |
| `play.info.name`, `.artist`, `.album`, `.graphicUri` | current track |
| `sys.net.wlan.rssi` | signal in percent |
| `sys.net.wlan.connectedSSID` | network name, as `array` |
| `sys.isu.state` | update check: idle, in progress, available, not available, failed (0 to 4) |
| `bluetooth.discoverableState` | whether pairing is active |
| `nav.preset.*` | `FS_NODE_BLOCKED` until navigation is switched on |

`afsapi` converts the signal with `percent × 0.6 − 80` dBm. On two speakers this came close to the values that the
Wi-Fi driver had written to crash reports.

### Multiroom

| Node | Content |
| --- | --- |
| `multiroom.group.state` | 0 solo, 1 member, 2 leader |
| `multiroom.group.id`, `.masterVolume` | current group |
| `multiroom.device.listAll` (list) | the other speakers, with `friendlyname`, `ipaddress`, `grouprole` |
| `multiroom.singlegroup.state` | write 1 to join, 0 to leave the one "Multi" group |

Reading `multiroom.singlegroup.state` returns `FS_NODE_DOES_NOT_EXIST`; writing `1` joins and `0` leaves
the network's Multi group. The first speaker to join leads the group, and members remain in Multi mode when
the leader leaves.

## Uptime

`http://192.0.2.10:8008/setup/eureka_info?params=device_info`, field `device_info.uptime`, in seconds. This is the
Google Cast service. The same answer holds identifiers of the device, so do not share it.

## Crash reports

The list `netremote.debug.incidentReport.list` has the fields `uuid`, `time` (Unix time) and `path`. The files are at
`http://192.0.2.10<path>`, as `.tar.gz` of about 1 MB. Up to five are kept.

Members used here: `dmesg`, `messages`, `messages.0` to `.3`, `logcat.log`, `ifconfig`, `marvell_stats/link_stats`.

| Message | Meaning |
| --- | --- |
| `has detected network failure` | restarted on purpose after losing the network |
| `EVENT: Link lost`, many times | Wi-Fi keeps dropping |
| no `inet addr` under `mlan0` in `ifconfig` | no IP address |
| `Too many open files` | out of file handles |
| `has not checked in, sending SIGABRT` | the watchdog stopped a frozen program |
| `Maximum number of retries was reached` from `fsbluetoothd` | gave up reconnecting Bluetooth |

Reports contain network names, MAC and IP addresses and paired devices. Do not post them in public.
