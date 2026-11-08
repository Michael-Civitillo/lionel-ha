# LionChief Bluetooth LE protocol

What is known about the protocol, where it comes from, and how to extend it. The implementation
lives in `custom_components/lionchief/lionchief_ble/` and has no Home Assistant dependencies.

## GATT

| Item | Value |
|---|---|
| Advertised service UUID | `e20a39f4-73f5-4bc4-a12f-17d1ad07a961` |
| Command characteristic (write) | `08590f7e-db05-467e-8757-72f6faeb13d4` |
| Status characteristic (notify) | `08590f7e-db05-467e-8757-72f6faeb14d3` |
| Device Information service | standard `0x180A` (model, serial, firmware, hardware, software, manufacturer) |
| Advertised name | `LC-<a>-<b>-<nnnn>-<xxxx>`, e.g. `LC-0-1-0429-754D` |

No pairing or bonding is used. The locomotive accepts one connection at a time and stops
advertising while connected. **It stops moving when its controller disconnects.**

## Frames

```
00 <opcode> <arguments...> <checksum>
checksum = (256 - (opcode + sum(arguments))) mod 256
```

Example: speed 16 → `00 45 10 AB`. Locomotives have been observed to accept frames with a wrong
checksum, but the integration always sends the value the official app sends.

## Commands

| Opcode | Arguments | Meaning | Confidence |
|---|---|---|---|
| `45` | `00`–`1F` | Speed 0–31 | confirmed |
| `46` | `01` / `02` | Forward / Reverse | confirmed |
| `47` | `01` / `00` | Bell on / off | confirmed |
| `48` | `01` / `00` | Horn (whistle) on / off | confirmed |
| `51` | `01` / `00` | Headlight on / off | confirmed |
| `4D` | `XX 00` | Announcement; `00` random, `01..` model specific phrase | confirmed |
| `4C` | `00`–`07` | Master volume | confirmed |
| `44` | `SS VV [PP]` | Volume (and optional pitch) per channel. `SS`: 01 horn, 02 bell, 03 speech, 04 engine. `VV` 0–15. `PP` −2…+2 as a signed byte | confirmed (ranges partly) |
| `4B` | `00 00` | Controller is leaving | confirmed |
| `52` | `01` / `00` | Smoke on / off | **experimental** (one source, never verified) |

Opcodes seen in captures of the official app but not decoded: `03`, `04 xx`, `20 xx`, `22 xx`,
`23`, `61`, `63 xx`. They are answered on the status characteristic with the opcode OR `0x80`
(`83`, `84`, `A0`, `A2`, `A3`).

## Status notifications

The only decoded frame is the status report:

```
00 81 02 <speed> <direction 01/02> 03 0C <flags>
flags: bit 2 (0x04) headlight on, bit 1 (0x02) bell on
```

Everything else is surfaced raw through the **Last status frame** sensor, the `lionchief_frame`
event and the diagnostics download.

## Discovering commands on newer locomotives

LionChief Plus 2.0, the 2023+ "Bluetooth 5.0" sets and Legacy engines with Bluetooth offer more
functions in the Lionel app (smoke, momentum, speed limit, couplers, crew talk). Their bytes are
not public yet. Ways to find them:

1. **Try candidates** with the `lionchief.send_command` service or `scripts/lionchief_cli.py raw`
   while watching the locomotive and the status frames (`--dump`).
2. **Capture the official app.** Android: enable *Bluetooth HCI snoop log* in developer options,
   use the Lionel app, pull the log and open it in Wireshark (filter `btatt`). iOS/macOS: use
   Apple's PacketLogger from the Additional Tools for Xcode. Every write to
   `...13d4` is a command; note what you pressed.
3. **Sniff the air** with an nRF52840 dongle and Wireshark if you want to see the hand-held
   remote talk to the engine.

Please share findings in a [compatibility report](https://github.com/Michael-Civitillo/lionel-ha/issues/new?template=compatibility_report.yml)
with the model number and firmware from the device page. New commands are added to
`lionchief_ble/commands.py` and gated by the capability profiles in `profiles.py`.

## Sources

- [Property404/lionchief-controller](https://github.com/Property404/lionchief-controller) and its
  Raspberry Pi fork: original Android HCI snoop captures, command table, checksum.
- [pedasmith/BluetoothDeviceController](https://github.com/pedasmith/BluetoothDeviceController):
  Windows implementation with capture notes, status frame layout.
- [thetestgame/pyLionChief](https://github.com/thetestgame/pyLionChief),
  [jasper-186/lionchief](https://github.com/jasper-186/lionchief): independent implementations
  confirming opcodes and UUIDs.
- [iamjoshk](https://github.com/iamjoshk/home-assistant-collection): ESPHome reference and the
  first Home Assistant integration.
