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

Example: speed 16 → `00 45 10 AB`.

The checksum formula comes from the original reverse engineering work. No public capture of the
official app shows the checksum byte, and locomotives have been observed to accept frames with a
wrong one, so two other conventions exist in community projects. The client library sends the
standard form by default and can be switched (`ChecksumMode`) for a locomotive that turns out to
be stricter. In Home Assistant the switch is *Configure → Advanced Bluetooth settings → Command
checksum*; the command line tool takes `--checksum`:

| Mode | Last byte | Speed 16 | Used by |
|---|---|---|---|
| `standard` (default) | `(256 - sum) mod 256` | `00 45 10 AB` | Property404 and most projects |
| `ones_complement` | `(255 - sum) mod 256` | `00 45 10 AA` | pedasmith's Windows implementation |
| `none` | no checksum byte | `00 45 10` | iamjoshk's ESPHome reference |

Commands are written with a response when the characteristic supports it (the default of the
Bluetooth library). `WriteMode` forces writes with or without a response (*Command write mode*
in the advanced options, `--write-mode` in the command line tool).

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
| `01` | none | Ask for the status (speed, direction, headlight, bell) | likely (capture notes) |
| `04` | `SS` | Ask for volume and pitch of channel `SS`; `00` asks for all four | likely (capture notes) |

## Questions and answers

The locomotive does not report anything by itself. It answers questions, and the opcodes follow
a pattern:

```
set      = question | 0x40      44 sets the sound settings that 04 asks for
answer   = question | 0x80      04 is answered with 84, on the status characteristic
```

Answers carry no checksum. Two of them are decoded:

```
question  00 01 FF
answer    00 81 02 <speed> <direction 01/02> <03|04> 0C <flags>
          flags: bit 2 (0x04) headlight on, bit 1 (0x02) bell on

question  00 04 <channel> <checksum>
answer    00 84 <channel> <volume> <pitch>               one channel
          00 84 00 <volume> <pitch> x 4                  all channels: horn, bell, speech, engine
          example: 00 84 00 0E FE 02 00 02 01 06 00      horn 14/-2, bell 2/0, speech 2/1, engine 6/0
```

With `sync_state` the client sends both questions after connecting, so direction, headlight,
bell, volumes and pitches show what the locomotive remembers instead of "unknown". Two rules
keep this safe:

- An answer never overrides a value that was commanded after the question was sent.
- The reported speed is kept for reference but never taken over. It is not established whether
  it is the commanded or the measured speed, and the client must never believe a stopped
  locomotive is moving (it would then keep the connection for ever).

Everything else that arrives is surfaced raw through the **Last status frame** sensor, the
`lionchief_frame` event and the diagnostics download.

## Opcodes that are not decoded

Seen in capture notes of the official app. `lionchief.send_command` and the command line tool can
send them for research.

| Opcode | What is known |
|---|---|
| `03` | Question, answered with `00 83 94 04 00 01` |
| `1F` | Question, answered with `00 9F 00 00 13 00` |
| `20 NN` | Reads 16 bytes of the locomotive's memory (block `NN`), answered with `A0` |
| `22`, `62` | Answered with `00 A2 ...` |
| `23` | Question, answered with `00 A3 ...` (may report the speed) |
| `61` | Unknown; the locomotive disconnected afterwards |
| `63 xx` | Sets a signed speed (reverse for small values), answered with `00 A3 ...` |
| `60` | **Not sent by the tools.** By the pattern above it is the write counterpart of `20`: it would change the locomotive's stored configuration |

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
