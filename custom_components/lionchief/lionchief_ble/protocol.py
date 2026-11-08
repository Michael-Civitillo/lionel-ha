"""Frame encoding and decoding for the LionChief BLE protocol.

Wire format::

    00 <opcode> <arguments...> <checksum>

where ``checksum = (256 - sum(opcode + arguments)) mod 256``. Locomotives have
been observed to accept frames with wrong checksums, but we always send the
value captured from the official app.

Every command has a small ``*_frame`` builder below. Builders validate their
arguments (``_ranged``/``_byte``) and never touch Bluetooth; the client sends
the bytes they return, and the tests compare them against captured frames.

To add a command: add the opcode to ``commands.py``, write a ``<name>_frame``
builder here, give it a worked example in ``tests/test_protocol.py``, then add
a ``set_<name>`` method to ``client.py``.
"""

from __future__ import annotations

from collections.abc import Iterable

from .commands import (
    OPCODE_ANNOUNCE,
    OPCODE_BELL,
    OPCODE_DIRECTION,
    OPCODE_DISCONNECT,
    OPCODE_HORN,
    OPCODE_LIGHTS,
    OPCODE_MASTER_VOLUME,
    OPCODE_SMOKE,
    OPCODE_SOUND_SETTINGS,
    OPCODE_SPEED,
)
from .const import (
    ANNOUNCEMENT_MAX,
    ANNOUNCEMENT_RANDOM,
    DEFAULT_PITCH_VOLUME,
    FRAME_HEADER,
    MASTER_VOLUME_MAX,
    MASTER_VOLUME_MIN,
    PITCH_MAX,
    PITCH_MIN,
    SOUND_VOLUME_MAX,
    SOUND_VOLUME_MIN,
    SPEED_MAX,
    SPEED_MIN,
)
from .models import Direction, SoundChannel, StatusUpdate, UnknownFrame

STATUS_OPCODE = 0x81
STATUS_SUBTYPE = 0x02
STATUS_FLAG_BELL = 0x02
STATUS_FLAG_LIGHTS = 0x04
STATUS_MIN_LENGTH = 8


def checksum(payload: Iterable[int]) -> int:
    """Return the checksum byte for ``opcode + arguments``."""
    return (-sum(payload)) & 0xFF


def _byte(name: str, value: int) -> int:
    value = int(value)
    if not 0 <= value <= 0xFF:
        raise ValueError(f"{name} must be a byte (0-255), got {value}")
    return value


def _ranged(name: str, value: int, minimum: int, maximum: int) -> int:
    value = int(value)
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}, got {value}")
    return value


def signed_byte(value: int) -> int:
    """Encode a small signed integer as a two's complement byte."""
    value = int(value)
    if not -128 <= value <= 127:
        raise ValueError(f"value must fit a signed byte, got {value}")
    return value & 0xFF


def build_frame(opcode: int, *arguments: int) -> bytes:
    """Build a complete frame including header and checksum."""
    payload = bytes([_byte("opcode", opcode), *(_byte("argument", arg) for arg in arguments)])
    return bytes([FRAME_HEADER, *payload, checksum(payload)])


def speed_frame(speed: int) -> bytes:
    """Set speed, 0 (stop) to 31."""
    return build_frame(OPCODE_SPEED, _ranged("speed", speed, SPEED_MIN, SPEED_MAX))


def direction_frame(direction: Direction | int) -> bytes:
    """Set the travel direction."""
    return build_frame(OPCODE_DIRECTION, Direction(direction).value)


def bell_frame(on: bool) -> bytes:
    """Ring (True) or silence (False) the bell."""
    return build_frame(OPCODE_BELL, 0x01 if on else 0x00)


def horn_frame(on: bool) -> bytes:
    """Start (True) or stop (False) the horn/whistle."""
    return build_frame(OPCODE_HORN, 0x01 if on else 0x00)


def lights_frame(on: bool) -> bytes:
    """Turn the headlight on or off."""
    return build_frame(OPCODE_LIGHTS, 0x01 if on else 0x00)


def smoke_frame(on: bool) -> bytes:
    """Turn the smoke unit on or off (experimental)."""
    return build_frame(OPCODE_SMOKE, 0x01 if on else 0x00)


def announce_frame(index: int = ANNOUNCEMENT_RANDOM) -> bytes:
    """Play announcement ``index``; 0 plays a random one."""
    return build_frame(
        OPCODE_ANNOUNCE,
        _ranged("announcement", index, ANNOUNCEMENT_RANDOM, ANNOUNCEMENT_MAX),
        0x00,
    )


def master_volume_frame(volume: int) -> bytes:
    """Set the master volume, 0 to 7."""
    return build_frame(
        OPCODE_MASTER_VOLUME,
        _ranged("master volume", volume, MASTER_VOLUME_MIN, MASTER_VOLUME_MAX),
    )


def sound_volume_frame(channel: SoundChannel | int, volume: int) -> bytes:
    """Set the volume of one sound channel, 0 to 15."""
    return build_frame(
        OPCODE_SOUND_SETTINGS,
        SoundChannel(channel).value,
        _ranged("sound volume", volume, SOUND_VOLUME_MIN, SOUND_VOLUME_MAX),
    )


def sound_pitch_frame(
    channel: SoundChannel | int, pitch: int, volume: int = DEFAULT_PITCH_VOLUME
) -> bytes:
    """Set the pitch (-2..2) of a sound channel.

    The command also carries a volume byte; pass the channel's current volume
    when it is known.
    """
    return build_frame(
        OPCODE_SOUND_SETTINGS,
        SoundChannel(channel).value,
        _ranged("sound volume", volume, SOUND_VOLUME_MIN, SOUND_VOLUME_MAX),
        signed_byte(_ranged("pitch", pitch, PITCH_MIN, PITCH_MAX)),
    )


def disconnect_frame() -> bytes:
    """Tell the locomotive that this controller is leaving."""
    return build_frame(OPCODE_DISCONNECT, 0x00, 0x00)


def parse_notification(data: bytes | bytearray) -> StatusUpdate | UnknownFrame:
    """Decode a notification received on the status characteristic.

    Only the status report ``00 81 02 <speed> <direction> 03 0C <flags>`` is
    understood today. Anything else is returned as :class:`UnknownFrame` so it
    can be logged, shown in diagnostics and decoded by the community later.
    To decode a new frame type, add a dataclass in ``models.py``, return it from
    here when the opcode matches, and copy its values into ``TrainState`` in
    ``client._notification_handler``.
    """
    raw = bytes(data)
    if (
        len(raw) >= STATUS_MIN_LENGTH
        and raw[0] == FRAME_HEADER
        and raw[1] == STATUS_OPCODE
        and raw[2] == STATUS_SUBTYPE
    ):
        flags = raw[7]
        return StatusUpdate(
            speed=min(raw[3], SPEED_MAX),
            direction=Direction.REVERSE if raw[4] == Direction.REVERSE else Direction.FORWARD,
            lights=bool(flags & STATUS_FLAG_LIGHTS),
            bell=bool(flags & STATUS_FLAG_BELL),
            raw=raw,
        )
    return UnknownFrame(raw=raw)


def frame_to_hex(data: bytes | bytearray) -> str:
    """Format bytes as ``00 45 10 AB``."""
    return " ".join(f"{byte:02X}" for byte in data)


def parse_hex_bytes(text: str) -> bytes:
    """Parse a user supplied hex string.

    Accepts ``00 52 01``, ``0x52,0x01``, ``52:01`` and ``5201``.
    """
    cleaned = text.strip().lower().replace("0x", "")
    for separator in (",", ":", "-", "_"):
        cleaned = cleaned.replace(separator, " ")
    parts = cleaned.split()
    if not parts:
        return b""
    if len(parts) == 1 and len(parts[0]) > 2:
        token = parts[0]
        if len(token) % 2:
            raise ValueError("hex string must have an even number of digits")
        parts = [token[i : i + 2] for i in range(0, len(token), 2)]
    try:
        values = [int(part, 16) for part in parts]
    except ValueError as err:
        raise ValueError(f"invalid hex byte in {text!r}") from err
    for value in values:
        _byte("byte", value)
    return bytes(values)
