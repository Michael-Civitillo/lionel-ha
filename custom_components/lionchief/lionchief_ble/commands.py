"""Data-driven registry of LionChief commands.

Every command the integration can send is declared here with the level of
confidence we have in it and where the knowledge came from. Experimental
commands are offered to users only through explicit opt-in (disabled-by-default
entities, raw command service).

The registry is informational: the bytes are built by ``protocol.py`` and sent
by ``client.py``. It feeds diagnostics, the command line tool and the docs, and
it is the place to record evidence when a command gets confirmed on hardware.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Final


class Confidence(StrEnum):
    """How sure we are that a command does what we think."""

    # Seen in several independent captures and implementations.
    CONFIRMED = "confirmed"
    # Documented by one source and consistent with captures.
    LIKELY = "likely"
    # Guessed or undecoded; off by default.
    EXPERIMENTAL = "experimental"


@dataclass(frozen=True, slots=True)
class CommandSpec:
    """Description of one command opcode.

    ``source`` names the captures or projects the knowledge comes from, so a
    future reader can judge it. Update it when a command is confirmed on a real
    locomotive.
    """

    key: str
    opcode: int
    description: str
    arguments: str
    confidence: Confidence
    source: str = "Property404 and pedasmith captures of the LionChief app"


# A query has the same opcode as the matching set command without bit 0x40,
# and the locomotive's answer carries the query opcode with bit 0x80 set.
RESPONSE_FLAG: Final = 0x80
OPCODE_QUERY_STATUS: Final = 0x01
OPCODE_QUERY_SOUND_SETTINGS: Final = 0x04

OPCODE_SOUND_SETTINGS: Final = 0x44
OPCODE_SPEED: Final = 0x45
OPCODE_DIRECTION: Final = 0x46
OPCODE_BELL: Final = 0x47
OPCODE_HORN: Final = 0x48
OPCODE_DISCONNECT: Final = 0x4B
OPCODE_MASTER_VOLUME: Final = 0x4C
OPCODE_ANNOUNCE: Final = 0x4D
OPCODE_LIGHTS: Final = 0x51
OPCODE_SMOKE: Final = 0x52

COMMANDS: Final[tuple[CommandSpec, ...]] = (
    CommandSpec(
        "query_status",
        OPCODE_QUERY_STATUS,
        "Ask for speed, direction, headlight and bell (answered with opcode 81)",
        "(none)",
        Confidence.LIKELY,
        source="pedasmith capture notes: seven question and answer samples",
    ),
    CommandSpec(
        "query_sound_settings",
        OPCODE_QUERY_SOUND_SETTINGS,
        "Ask for volume and pitch of a sound channel (answered with opcode 84)",
        "<channel 1-4 | 00 for all>",
        Confidence.LIKELY,
        source="pedasmith capture notes: five question and answer samples",
    ),
    CommandSpec(
        "sound_settings",
        OPCODE_SOUND_SETTINGS,
        "Per-channel volume and optional pitch",
        "<channel 1-4> <volume 0-15> [<pitch -2..2>]",
        Confidence.CONFIRMED,
    ),
    CommandSpec("speed", OPCODE_SPEED, "Set speed", "<speed 0-31>", Confidence.CONFIRMED),
    CommandSpec(
        "direction",
        OPCODE_DIRECTION,
        "Set direction",
        "<01 forward | 02 reverse>",
        Confidence.CONFIRMED,
    ),
    CommandSpec("bell", OPCODE_BELL, "Bell on/off", "<01 on | 00 off>", Confidence.CONFIRMED),
    CommandSpec(
        "horn", OPCODE_HORN, "Horn/whistle on/off", "<01 on | 00 off>", Confidence.CONFIRMED
    ),
    CommandSpec(
        "disconnect",
        OPCODE_DISCONNECT,
        "Tell the locomotive the controller is leaving",
        "00 00",
        Confidence.CONFIRMED,
    ),
    CommandSpec(
        "master_volume",
        OPCODE_MASTER_VOLUME,
        "Master volume",
        "<volume 0-7>",
        Confidence.CONFIRMED,
    ),
    CommandSpec(
        "announce",
        OPCODE_ANNOUNCE,
        "Play an announcement (0 = random, 1..n = model specific phrase)",
        "<index 0-8> 00",
        Confidence.CONFIRMED,
    ),
    CommandSpec(
        "lights", OPCODE_LIGHTS, "Headlight on/off", "<01 on | 00 off>", Confidence.CONFIRMED
    ),
    CommandSpec(
        "smoke",
        OPCODE_SMOKE,
        "Smoke unit on/off (guessed, never confirmed on hardware)",
        "<01 on | 00 off>",
        Confidence.EXPERIMENTAL,
        source="guess from a third-party integration; no capture exists",
    ),
)

COMMANDS_BY_KEY: Final[dict[str, CommandSpec]] = {spec.key: spec for spec in COMMANDS}
COMMANDS_BY_OPCODE: Final[dict[int, CommandSpec]] = {spec.opcode: spec for spec in COMMANDS}

# Opcodes seen in packet captures of the official app that nobody has decoded
# yet. They are listed so the raw command tooling can label them.
OBSERVED_UNDECODED_OPCODES: Final[dict[int, str]] = {
    0x03: "query, answered with 00 83 94 04 00 01",
    0x1F: "query, answered with 00 9F 00 00 13 00",
    0x20: "reads a 16 byte block of the locomotive's memory (argument = block number)",
    0x22: "query, answered with 00 A2 ...",
    0x23: "query, answered with 00 A3 ... (may report speed)",
    0x61: "unknown, the locomotive disconnected afterwards",
    0x62: "unknown, answered with 00 A2 00 00 00 00 00",
    0x63: "sets a signed speed (reverse for small arguments) and answers with 00 A3 ...",
}

# Opcodes the raw command tools refuse to send without an explicit override.
# 0x60 looks like the write counterpart of the 0x20 memory read: writing the
# locomotive's stored configuration (speed table, sound settings) blindly could
# leave it misbehaving for good.
RISKY_OPCODES: Final[dict[int, str]] = {
    0x60: "appears to write the locomotive's configuration memory",
}
