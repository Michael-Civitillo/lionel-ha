#!/usr/bin/env python3
"""Command line tool to talk to a Lionel LionChief locomotive without Home Assistant.

Runs anywhere bleak runs, including macOS (CoreBluetooth), so the protocol can
be verified against a locomotive before the Home Assistant plumbing is involved.

    pip install bleak bleak-retry-connector
    python scripts/lionchief_cli.py scan
    python scripts/lionchief_cli.py status <address-or-name>
    python scripts/lionchief_cli.py drive <address-or-name>

Compatibility switches for locomotives that ignore every command (the same
ones as the integration's advanced options):

    --checksum standard|ones_complement|none
    --write-mode auto|with_response|without_response

Note: a LionChief locomotive stops as soon as its controller disconnects, so
one-shot motion commands (``speed``) need ``--hold`` or use ``drive``/``monitor``.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Awaitable, Callable
import contextlib
from contextlib import ExitStack
from datetime import datetime
import logging
from pathlib import Path
import sys
import threading
from typing import TextIO

from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice

# Import the protocol package without importing the Home Assistant integration.
# The integration's folder is only on the path for this import: it also holds
# modules such as select.py that would shadow the standard library.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "custom_components" / "lionchief"))
from lionchief_ble import (
    COMMANDS,
    LOCAL_NAME_PREFIX,
    SERVICE_UUID,
    ChecksumMode,
    Direction,
    LionChiefClient,
    SoundChannel,
    SoundSettings,
    StatusUpdate,
    TrainState,
    WriteMode,
    frame_to_hex,
    parse_hex_bytes,
)

sys.path.pop(0)

_LOGGER = logging.getLogger("lionchief_cli")

CHANNELS = {
    "horn": SoundChannel.HORN,
    "bell": SoundChannel.BELL,
    "speech": SoundChannel.SPEECH,
    "engine": SoundChannel.ENGINE,
}
# How long ``status`` waits for the locomotive to answer the state questions.
STATUS_WAIT = 3.0

HELP_DRIVE = """\
Commands (press Enter after each):
  s <0-31>        set speed            x            stop (speed 0)
  f / r           forward / reverse    h [seconds]  horn blast (default 1 s)
  b on|off        bell                 l on|off     headlight
  a [0-8]         announcement         v <master|horn|bell|speech|engine> <n>
  p <horn|bell|speech|engine> <-2..2>  pitch        smoke on|off (experimental)
  raw <hex bytes> send opcode + args, e.g. "raw 63 02"
  frames          show recent status frames      ?  this help
  q               release the locomotive and quit
"""


def _is_lionchief(device: BLEDevice, service_uuids: list[str], name: str | None) -> bool:
    if SERVICE_UUID in {uuid.lower() for uuid in service_uuids}:
        return True
    return bool((name or device.name or "").startswith(LOCAL_NAME_PREFIX))


async def find_device(identifier: str, scan_timeout: float) -> BLEDevice:
    """Find a locomotive by address, UUID (macOS) or advertised name."""
    device = await BleakScanner.find_device_by_address(identifier, timeout=scan_timeout)
    if device is not None:
        return device
    device = await BleakScanner.find_device_by_filter(
        lambda dev, adv: (dev.name or adv.local_name or "").lower() == identifier.lower(),
        timeout=scan_timeout,
    )
    if device is None:
        raise SystemExit(
            f"Could not find {identifier!r}. Is track power on and the remote switched off?"
        )
    return device


async def cmd_scan(args: argparse.Namespace) -> None:
    print(f"Scanning for {args.timeout:.0f} seconds...")
    found = await BleakScanner.discover(timeout=args.timeout, return_adv=True)
    rows = []
    for device, adv in found.values():
        is_train = _is_lionchief(device, list(adv.service_uuids), adv.local_name)
        if not is_train and not args.all:
            continue
        rows.append((device.address, adv.local_name or device.name or "", adv.rssi, is_train))
    if not rows:
        print("No LionChief locomotive seen. Power the track and switch the remote off.")
        return
    for address, name, rssi, is_train in sorted(rows, key=lambda row: row[2], reverse=True):
        marker = "LionChief" if is_train else "         "
        print(f"{marker}  {address:<38} {rssi:>5} dBm  {name}")


class Session:
    """Owns a client for the duration of one CLI command."""

    def __init__(
        self,
        device: BLEDevice,
        dump: TextIO | None,
        *,
        checksum: str = ChecksumMode.STANDARD,
        write_mode: str = WriteMode.AUTO,
        sync_state: bool = False,
    ) -> None:
        self.client = LionChiefClient(
            device,
            idle_timeout=None,
            checksum_mode=checksum,
            write_mode=write_mode,
            sync_state=sync_state,
        )
        self.dump = dump
        self.client.register_frame_callback(self._on_frame)

    def _on_frame(self, raw: bytes, parsed: object) -> None:
        stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        text = frame_to_hex(raw)
        details = parsed.as_dict() if isinstance(parsed, StatusUpdate | SoundSettings) else None
        decoded = f"  -> {details}" if details else ""
        print(f"[{stamp}] RX {text}{decoded}")
        if self.dump is not None:
            self.dump.write(f"{stamp} RX {text}\n")
            self.dump.flush()

    async def close(self) -> None:
        await self.client.stop()


async def with_session(
    args: argparse.Namespace,
    action: Callable[[Session], Awaitable[None]],
    *,
    sync_state: bool = False,
) -> None:
    device = await find_device(args.device, args.timeout)
    session = Session(
        device,
        args.dump_file,
        checksum=args.checksum,
        write_mode=args.write_mode,
        sync_state=sync_state,
    )
    try:
        await session.client.connect()
        # The identity is read in the background once the connection is up.
        await session.client.wait_until_synced()
        identity = session.client.identity
        if identity and not identity.is_empty:
            print(f"Connected to {session.client.name}: {identity}")
        else:
            print(f"Connected to {session.client.name}")
        await action(session)
        hold = getattr(args, "hold", 0) or 0
        if hold:
            print(f"Holding the connection for {hold:.0f} s (Ctrl-C to release early)...")
            await asyncio.sleep(hold)
    finally:
        await session.close()


async def cmd_info(args: argparse.Namespace) -> None:
    device = await find_device(args.device, args.timeout)
    print(f"Device: {device.name} ({device.address})")
    async with BleakClient(device) as bleak_client:
        for service in bleak_client.services:
            print(f"Service {service.uuid}  {service.description}")
            for char in service.characteristics:
                props = ",".join(char.properties)
                value = ""
                if "read" in char.properties:
                    try:
                        data = await bleak_client.read_gatt_char(char)
                        value = f"  = {frame_to_hex(data)}"
                        if data and all(32 <= byte < 127 or byte == 0 for byte in data):
                            value += f" ({bytes(data).rstrip(b'\\x00').decode()!r})"
                    except Exception as err:
                        value = f"  (read failed: {err})"
                print(f"  Characteristic {char.uuid}  [{props}]{value}")
    print("\nKnown LionChief commands:")
    for spec in COMMANDS:
        print(f"  {spec.opcode:02X}  {spec.key:<15} {spec.arguments:<40} {spec.confidence}")


def format_status(session: Session) -> list[str]:
    """Describe what the locomotive reported, one line per topic."""
    state = session.client.state
    lines = []
    status = state.last_status
    if status is None:
        lines.append("No status answer (this locomotive may not support the status question).")
    else:
        lines.append(
            f"Reported speed {status.speed}, {status.direction.name.lower()}, "
            f"headlight {'on' if status.lights else 'off'}, bell {'on' if status.bell else 'off'}"
        )
    if not state.sound_volumes and not state.sound_pitches:
        lines.append("No sound settings answer.")
    for name, channel in CHANNELS.items():
        volume = state.sound_volumes.get(channel)
        pitch = state.sound_pitches.get(channel)
        if volume is not None or pitch is not None:
            lines.append(f"{name.capitalize():<7} volume {volume}, pitch {pitch}")
    return lines


async def cmd_status(args: argparse.Namespace) -> None:
    async def action(session: Session) -> None:
        # The answers arrive as notifications shortly after the questions.
        answered = asyncio.Event()

        def _check(state: TrainState) -> None:
            if state.last_status is not None and state.sound_volumes:
                answered.set()

        unsubscribe = session.client.register_callback(_check)
        _check(session.client.state)
        try:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(STATUS_WAIT):
                    await answered.wait()
        finally:
            unsubscribe()
        for line in format_status(session):
            print(line)

    await with_session(args, action, sync_state=True)


async def cmd_speed(args: argparse.Namespace) -> None:
    async def action(session: Session) -> None:
        await session.client.set_speed(args.value)
        print(f"Speed set to {args.value}")
        if args.value and not args.hold:
            print("Note: the locomotive stops when this tool disconnects; use --hold or 'drive'.")

    await with_session(args, action)


async def cmd_simple(args: argparse.Namespace) -> None:
    async def action(session: Session) -> None:
        client = session.client
        if args.command == "stop":
            await client.stop_train()
        elif args.command == "dir":
            await client.set_direction(
                Direction.REVERSE if args.value.startswith("r") else Direction.FORWARD
            )
        elif args.command == "horn":
            await client.horn_pulse(args.seconds)
        elif args.command == "bell":
            await client.set_bell(args.value == "on")
        elif args.command == "lights":
            await client.set_lights(args.value == "on")
        elif args.command == "smoke":
            await client.set_smoke(args.value == "on")
        elif args.command == "announce":
            await client.announce(args.value)
        elif args.command == "volume":
            if args.channel == "master":
                await client.set_master_volume(args.value)
            else:
                await client.set_sound_volume(CHANNELS[args.channel], args.value)
        elif args.command == "pitch":
            await client.set_sound_pitch(CHANNELS[args.channel], args.value)
        elif args.command == "raw":
            payload = parse_hex_bytes(" ".join(args.bytes))
            frame = await client.send_raw(payload[0], *payload[1:])
            print(f"TX {frame_to_hex(frame)}")
        print("Done")

    await with_session(args, action)


async def cmd_monitor(args: argparse.Namespace) -> None:
    async def action(session: Session) -> None:
        print("Listening for status frames (Ctrl-C to stop)...")
        if args.seconds:
            await asyncio.sleep(args.seconds)
        else:
            await asyncio.Event().wait()

    await with_session(args, action)


class LineReader:
    """Read lines from standard input in a daemon thread.

    ``asyncio.to_thread(input)`` would keep the program running after Ctrl-C
    until Enter is pressed, because Python waits for its worker threads to
    finish. A daemon thread does not hold the program open.
    """

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream if stream is not None else sys.stdin
        self._loop = asyncio.get_running_loop()
        self._lines: asyncio.Queue[str | None] = asyncio.Queue()
        threading.Thread(target=self._run, name="lionchief-stdin", daemon=True).start()

    def _run(self) -> None:
        while True:
            try:
                text = self._stream.readline()
            except (OSError, ValueError):
                text = ""
            line = text.rstrip("\r\n") if text else None  # "" means end of input
            try:
                self._loop.call_soon_threadsafe(self._lines.put_nowait, line)
            except RuntimeError:  # the event loop has already closed
                return
            if line is None:
                return

    async def readline(self, prompt: str = "") -> str | None:
        """Return the next line without its line ending, or None at end of input."""
        if prompt:
            print(prompt, end="", flush=True)
        return await self._lines.get()


async def run_drive_command(client: LionChiefClient, line: str) -> bool:
    """Run one ``drive`` command; return False when the user wants to quit."""
    parts = line.split()
    if not parts:
        return True
    verb, rest = parts[0].lower(), parts[1:]
    try:
        if verb == "q":
            return False
        if verb == "?":
            print(HELP_DRIVE)
        elif verb == "s":
            await client.set_speed(int(rest[0]))
        elif verb == "x":
            await client.stop_train()
        elif verb == "f":
            await client.set_direction(Direction.FORWARD)
        elif verb == "r":
            await client.set_direction(Direction.REVERSE)
        elif verb == "h":
            await client.horn_pulse(float(rest[0]) if rest else 1.0)
        elif verb == "b":
            await client.set_bell(rest[0] == "on")
        elif verb == "l":
            await client.set_lights(rest[0] == "on")
        elif verb == "smoke":
            await client.set_smoke(rest[0] == "on")
        elif verb == "a":
            await client.announce(int(rest[0]) if rest else 0)
        elif verb == "v":
            if rest[0] == "master":
                await client.set_master_volume(int(rest[1]))
            else:
                await client.set_sound_volume(CHANNELS[rest[0]], int(rest[1]))
        elif verb == "p":
            await client.set_sound_pitch(CHANNELS[rest[0]], int(rest[1]))
        elif verb == "raw":
            payload = parse_hex_bytes(" ".join(rest))
            frame = await client.send_raw(payload[0], *payload[1:])
            print(f"TX {frame_to_hex(frame)}")
        elif verb == "frames":
            for frame in client.frames:
                print(f"  {frame_to_hex(frame)}")
        else:
            print("Unknown command, type ? for help")
    except (IndexError, ValueError, KeyError) as err:
        print(f"Bad arguments ({err}); type ? for help")
    except Exception as err:
        print(f"Command failed: {err}")
    return True


async def drive_loop(client: LionChiefClient, reader: LineReader) -> None:
    """Read and run ``drive`` commands until ``q`` or the end of input."""
    while True:
        line = await reader.readline("lionchief> ")
        if line is None or not await run_drive_command(client, line):
            return


async def cmd_drive(args: argparse.Namespace) -> None:
    async def action(session: Session) -> None:
        print(HELP_DRIVE)
        await drive_loop(session.client, LineReader())

    await with_session(args, action)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--debug", action="store_true", help="show every frame and BLE detail")
    parser.add_argument("--timeout", type=float, default=10.0, help="scan timeout in seconds")
    parser.add_argument("--dump", help="append every received frame to this file")
    parser.add_argument(
        "--checksum",
        choices=[mode.value for mode in ChecksumMode],
        default=ChecksumMode.STANDARD.value,
        help="how the last byte of every command is calculated",
    )
    parser.add_argument(
        "--write-mode",
        choices=[mode.value for mode in WriteMode],
        default=WriteMode.AUTO.value,
        help="whether to wait for the locomotive to confirm each command",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="list LionChief locomotives in range")
    scan.add_argument("--all", action="store_true", help="show every BLE device")
    scan.set_defaults(func=cmd_scan)

    def device_parser(name: str, help_text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("device", help="address, UUID (macOS) or advertised name")
        p.add_argument("--hold", type=float, default=0, help="keep the connection for N seconds")
        return p

    device_parser("info", "dump GATT services and identity").set_defaults(func=cmd_info)
    device_parser("status", "ask the locomotive for its state").set_defaults(func=cmd_status)
    speed = device_parser("speed", "set speed 0-31")
    speed.add_argument("value", type=int)
    speed.set_defaults(func=cmd_speed)
    device_parser("stop", "stop the locomotive").set_defaults(func=cmd_simple)
    direction = device_parser("dir", "set direction")
    direction.add_argument("value", choices=["forward", "reverse", "f", "r"])
    direction.set_defaults(func=cmd_simple)
    horn = device_parser("horn", "blast the horn")
    horn.add_argument("--seconds", type=float, default=1.0)
    horn.set_defaults(func=cmd_simple)
    for name in ("bell", "lights", "smoke"):
        p = device_parser(name, f"{name} on/off")
        p.add_argument("value", choices=["on", "off"])
        p.set_defaults(func=cmd_simple)
    announce = device_parser("announce", "play announcement 0 (random) to 8")
    announce.add_argument("value", type=int, nargs="?", default=0)
    announce.set_defaults(func=cmd_simple)
    volume = device_parser("volume", "set a volume")
    volume.add_argument("channel", choices=["master", *CHANNELS])
    volume.add_argument("value", type=int)
    volume.set_defaults(func=cmd_simple)
    pitch = device_parser("pitch", "set a sound's pitch -2..2")
    pitch.add_argument("channel", choices=list(CHANNELS))
    pitch.add_argument("value", type=int)
    pitch.set_defaults(func=cmd_simple)
    raw = device_parser("raw", "send a raw command: opcode then argument bytes in hex")
    raw.add_argument("bytes", nargs="+")
    raw.set_defaults(func=cmd_simple)
    monitor = device_parser("monitor", "stay connected and print status frames")
    monitor.add_argument("--seconds", type=float, default=0, help="0 = until Ctrl-C")
    monitor.set_defaults(func=cmd_monitor)
    device_parser("drive", "interactive throttle").set_defaults(func=cmd_drive)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if not args.debug:
        logging.getLogger("bleak").setLevel(logging.WARNING)
    with ExitStack() as stack:
        args.dump_file = (
            stack.enter_context(Path(args.dump).open("a", encoding="utf-8")) if args.dump else None
        )
        try:
            asyncio.run(args.func(args))
        except KeyboardInterrupt:
            print("\nReleased the locomotive.")


if __name__ == "__main__":
    main()
