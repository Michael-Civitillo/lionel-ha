"""Data models for the LionChief BLE protocol."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from enum import IntEnum, StrEnum
from typing import Any

from .const import LOCAL_NAME_PREFIX


class Direction(IntEnum):
    """Travel direction as encoded on the wire."""

    FORWARD = 0x01
    REVERSE = 0x02


class SoundChannel(IntEnum):
    """Sound channels addressed by the sound settings command (0x44)."""

    HORN = 0x01
    BELL = 0x02
    SPEECH = 0x03
    ENGINE = 0x04


class WriteMode(StrEnum):
    """How commands are written to the locomotive's command characteristic.

    ``AUTO`` waits for the locomotive to acknowledge every write when the
    characteristic supports it (most reliable). ``WITHOUT_RESPONSE`` does not
    wait (fastest, errors go unnoticed). ``WITH_RESPONSE`` always waits.
    """

    AUTO = "auto"
    WITH_RESPONSE = "with_response"
    WITHOUT_RESPONSE = "without_response"

    @property
    def response(self) -> bool | None:
        """Return the ``response`` argument for bleak's ``write_gatt_char``."""
        if self is WriteMode.AUTO:
            return None
        return self is WriteMode.WITH_RESPONSE


@dataclass(frozen=True, slots=True)
class DeviceIdentity:
    """Strings read from the standard Device Information service."""

    model_number: str | None = None
    serial_number: str | None = None
    firmware_revision: str | None = None
    hardware_revision: str | None = None
    software_revision: str | None = None
    manufacturer_name: str | None = None

    @property
    def is_empty(self) -> bool:
        """Return True when nothing could be read."""
        return all(getattr(self, f.name) is None for f in fields(self))

    def as_dict(self) -> dict[str, str | None]:
        """Return a JSON friendly representation."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> DeviceIdentity | None:
        """Rebuild an identity from a stored dictionary."""
        if not data:
            return None
        known = {f.name for f in fields(cls)}
        return cls(
            **{
                key: (str(value) if value is not None else None)
                for key, value in data.items()
                if key in known
            }
        )


@dataclass(frozen=True, slots=True)
class LocalNameInfo:
    """Decoded advertised name, e.g. ``LC-0-1-0429-754D``.

    The meaning of the individual fields is not documented by Lionel; they are
    kept so capability profiles can key on them once more engines are seen.
    """

    raw: str
    fields: tuple[str, ...]

    @property
    def is_lionchief(self) -> bool:
        """Return True when the name carries the LionChief prefix."""
        return self.raw.startswith(LOCAL_NAME_PREFIX)

    @classmethod
    def parse(cls, name: str | None) -> LocalNameInfo | None:
        """Parse an advertised local name."""
        if not name:
            return None
        body = name[len(LOCAL_NAME_PREFIX) :] if name.startswith(LOCAL_NAME_PREFIX) else ""
        parts = tuple(part for part in body.split("-") if part) if body else ()
        return cls(raw=name, fields=parts)


@dataclass(frozen=True, slots=True)
class StatusUpdate:
    """A decoded status notification (``00 81 02 ...``)."""

    speed: int
    direction: Direction
    lights: bool
    bell: bool
    raw: bytes

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON friendly representation."""
        return {
            "speed": self.speed,
            "direction": self.direction.name.lower(),
            "lights": self.lights,
            "bell": self.bell,
        }


@dataclass(frozen=True, slots=True)
class SoundSettings:
    """A decoded sound settings answer (``00 84 ...``).

    Holds the volume (0-15) and pitch (-2..2) the locomotive reports for one
    sound channel, or for all four when every channel was asked for.
    """

    volumes: dict[SoundChannel, int]
    pitches: dict[SoundChannel, int]
    raw: bytes

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON friendly representation."""
        return {
            "volumes": {channel.name.lower(): value for channel, value in self.volumes.items()},
            "pitches": {channel.name.lower(): value for channel, value in self.pitches.items()},
        }


@dataclass(frozen=True, slots=True)
class UnknownFrame:
    """A notification we cannot decode yet."""

    raw: bytes

    @property
    def opcode(self) -> int | None:
        """Return the opcode byte of the frame, if present."""
        return self.raw[1] if len(self.raw) >= 2 else None

    def as_dict(self) -> None:
        """Return None: there is nothing decoded to show."""
        return None


@dataclass(slots=True)
class TrainState:
    """Last known (mostly optimistic) state of a locomotive.

    The locomotive only reports its state when asked, so most fields remember
    the last command we sent. ``None`` means "not known yet". After connecting
    the client can ask for the status (direction, headlight, bell) and the
    sound settings (volumes, pitches) and fill them in from the answers. One
    instance lives in the client and is shared with the coordinator and
    entities; only the client mutates it.
    """

    speed: int = 0
    direction: Direction = Direction.FORWARD
    bell: bool | None = None
    horn: bool | None = None
    lights: bool | None = None
    smoke: bool | None = None
    master_volume: int | None = None
    sound_volumes: dict[SoundChannel, int] = field(default_factory=dict)
    sound_pitches: dict[SoundChannel, int] = field(default_factory=dict)
    connected: bool = False
    rssi: int | None = None
    last_frame: bytes | None = None
    last_status: StatusUpdate | None = None

    @property
    def moving(self) -> bool:
        """Return True when the locomotive was last told to move."""
        return self.speed > 0

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON friendly representation for diagnostics."""
        return {
            "speed": self.speed,
            "direction": self.direction.name.lower(),
            "bell": self.bell,
            "horn": self.horn,
            "lights": self.lights,
            "smoke": self.smoke,
            "master_volume": self.master_volume,
            "sound_volumes": {
                channel.name.lower(): value for channel, value in self.sound_volumes.items()
            },
            "sound_pitches": {
                channel.name.lower(): value for channel, value in self.sound_pitches.items()
            },
            "connected": self.connected,
            "rssi": self.rssi,
            "last_frame": self.last_frame.hex(" ").upper() if self.last_frame else None,
            "last_status": self.last_status.as_dict() if self.last_status else None,
        }
