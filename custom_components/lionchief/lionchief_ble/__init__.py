"""Home Assistant independent client library for Lionel LionChief locomotives."""

from .client import LionChiefClient
from .commands import (
    COMMANDS,
    COMMANDS_BY_KEY,
    COMMANDS_BY_OPCODE,
    OBSERVED_UNDECODED_OPCODES,
    CommandSpec,
    Confidence,
)
from .const import (
    COMMAND_CHAR_UUID,
    LOCAL_NAME_PREFIX,
    SERVICE_UUID,
    SPEED_MAX,
    SPEED_MIN,
    STATUS_CHAR_UUID,
)
from .exceptions import (
    CharacteristicMissingError,
    ClientStoppedError,
    LionChiefError,
    NotConnectedError,
)
from .models import (
    DeviceIdentity,
    Direction,
    LocalNameInfo,
    SoundChannel,
    StatusUpdate,
    TrainState,
    UnknownFrame,
)
from .protocol import (
    build_frame,
    checksum,
    frame_to_hex,
    parse_hex_bytes,
    parse_notification,
)

__all__ = [
    "COMMANDS",
    "COMMANDS_BY_KEY",
    "COMMANDS_BY_OPCODE",
    "COMMAND_CHAR_UUID",
    "LOCAL_NAME_PREFIX",
    "OBSERVED_UNDECODED_OPCODES",
    "SERVICE_UUID",
    "SPEED_MAX",
    "SPEED_MIN",
    "STATUS_CHAR_UUID",
    "CharacteristicMissingError",
    "ClientStoppedError",
    "CommandSpec",
    "Confidence",
    "DeviceIdentity",
    "Direction",
    "LionChiefClient",
    "LionChiefError",
    "LocalNameInfo",
    "NotConnectedError",
    "SoundChannel",
    "StatusUpdate",
    "TrainState",
    "UnknownFrame",
    "build_frame",
    "checksum",
    "frame_to_hex",
    "parse_hex_bytes",
    "parse_notification",
]
