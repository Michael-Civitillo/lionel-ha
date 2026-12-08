"""Tests for frame encoding and decoding."""

from __future__ import annotations

import pytest

from custom_components.lionchief.lionchief_ble.commands import (
    COMMANDS,
    COMMANDS_BY_KEY,
    COMMANDS_BY_OPCODE,
    OBSERVED_UNDECODED_OPCODES,
    RISKY_OPCODES,
    Confidence,
)
from custom_components.lionchief.lionchief_ble.models import (
    DeviceIdentity,
    Direction,
    LocalNameInfo,
    SoundChannel,
    SoundSettings,
    StatusUpdate,
    TrainState,
    UnknownFrame,
    WriteMode,
)
from custom_components.lionchief.lionchief_ble.protocol import (
    SOUND_SETTINGS_OPCODE,
    STATUS_OPCODE,
    ChecksumMode,
    announce_frame,
    apply_checksum_mode,
    bell_frame,
    build_frame,
    checksum,
    direction_frame,
    disconnect_frame,
    frame_to_hex,
    from_signed_byte,
    horn_frame,
    lights_frame,
    master_volume_frame,
    ones_complement_checksum,
    parse_hex_bytes,
    parse_notification,
    signed_byte,
    smoke_frame,
    sound_pitch_frame,
    sound_settings_query_frame,
    sound_volume_frame,
    speed_frame,
    status_query_frame,
)


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (bytes([0x45, 0x10]), 0xAB),
        (bytes([0x46, 0x01]), 0xB9),
        (bytes([0x48, 0x01]), 0xB7),
        (bytes([0x4D, 0x00, 0x00]), 0xB3),
        (bytes([0x51, 0x01]), 0xAE),
        (bytes([0x45, 0x00]), 0xBB),
    ],
)
def test_checksum_matches_published_captures(payload: bytes, expected: int) -> None:
    assert checksum(payload) == expected


@pytest.mark.parametrize(
    ("frame", "expected_hex"),
    [
        (speed_frame(0x10), "00 45 10 AB"),
        (speed_frame(0), "00 45 00 BB"),
        (speed_frame(31), "00 45 1F 9C"),
        (direction_frame(Direction.FORWARD), "00 46 01 B9"),
        (direction_frame(Direction.REVERSE), "00 46 02 B8"),
        (bell_frame(True), "00 47 01 B8"),
        (bell_frame(False), "00 47 00 B9"),
        (horn_frame(True), "00 48 01 B7"),
        (horn_frame(False), "00 48 00 B8"),
        (lights_frame(True), "00 51 01 AE"),
        (lights_frame(False), "00 51 00 AF"),
        (smoke_frame(True), "00 52 01 AD"),
        (announce_frame(), "00 4D 00 00 B3"),
        (announce_frame(3), "00 4D 03 00 B0"),
        (master_volume_frame(7), "00 4C 07 AD"),
        (sound_volume_frame(SoundChannel.HORN, 15), "00 44 01 0F AC"),
        (sound_volume_frame(SoundChannel.ENGINE, 0), "00 44 04 00 B8"),
        (sound_pitch_frame(SoundChannel.BELL, -2), "00 44 02 0E FE AE"),
        (sound_pitch_frame(SoundChannel.HORN, 2, volume=5), "00 44 01 05 02 B4"),
        (disconnect_frame(), "00 4B 00 00 B5"),
        (status_query_frame(), "00 01 FF"),
        (sound_settings_query_frame(), "00 04 00 FC"),
        (sound_settings_query_frame(SoundChannel.SPEECH), "00 04 03 F9"),
    ],
)
def test_frames(frame: bytes, expected_hex: str) -> None:
    assert frame_to_hex(frame) == expected_hex
    # Every frame is self consistent: header, payload, checksum.
    assert frame[0] == 0
    assert checksum(frame[1:-1]) == frame[-1]


def test_build_frame_rejects_out_of_range_bytes() -> None:
    with pytest.raises(ValueError):
        build_frame(0x100)
    with pytest.raises(ValueError):
        build_frame(0x45, -1)


@pytest.mark.parametrize(
    ("factory", "value"),
    [
        (speed_frame, 32),
        (speed_frame, -1),
        (master_volume_frame, 8),
        (announce_frame, 9),
        (lambda v: sound_volume_frame(SoundChannel.BELL, v), 16),
        (lambda v: sound_pitch_frame(SoundChannel.BELL, v), 3),
        (lambda v: sound_pitch_frame(SoundChannel.BELL, 0, volume=v), 16),
    ],
)
def test_range_validation(factory, value) -> None:
    with pytest.raises(ValueError):
        factory(value)


def test_signed_byte() -> None:
    assert signed_byte(-2) == 0xFE
    assert signed_byte(-1) == 0xFF
    assert signed_byte(0) == 0
    assert signed_byte(2) == 2
    with pytest.raises(ValueError):
        signed_byte(200)


@pytest.mark.parametrize("value", [-128, -2, -1, 0, 1, 2, 127])
def test_signed_byte_roundtrip(value: int) -> None:
    assert from_signed_byte(signed_byte(value)) == value


@pytest.mark.parametrize(
    ("mode", "expected_hex"),
    [
        (ChecksumMode.STANDARD, "00 45 10 AB"),
        (ChecksumMode.ONES_COMPLEMENT, "00 45 10 AA"),
        (ChecksumMode.NONE, "00 45 10"),
    ],
)
def test_checksum_modes(mode: ChecksumMode, expected_hex: str) -> None:
    assert frame_to_hex(apply_checksum_mode(speed_frame(0x10), mode)) == expected_hex


def test_ones_complement_checksum_is_one_less_than_the_standard_one() -> None:
    for payload in (bytes([0x45, 0x10]), bytes([0x4D, 0x00, 0x00]), bytes([0x51, 0x01])):
        assert ones_complement_checksum(payload) == (checksum(payload) - 1) & 0xFF
    # Both wrap around correctly.
    assert checksum(bytes([0x00])) == 0x00
    assert ones_complement_checksum(bytes([0x00])) == 0xFF


def test_checksum_mode_accepts_stored_text() -> None:
    assert ChecksumMode("ones_complement") is ChecksumMode.ONES_COMPLEMENT
    with pytest.raises(ValueError):
        ChecksumMode("crc")


def test_write_mode_maps_to_the_bleak_argument() -> None:
    assert WriteMode("auto").response is None
    assert WriteMode.WITH_RESPONSE.response is True
    assert WriteMode.WITHOUT_RESPONSE.response is False


def test_answer_opcodes_follow_the_query_opcodes() -> None:
    assert STATUS_OPCODE == 0x81
    assert SOUND_SETTINGS_OPCODE == 0x84
    assert COMMANDS_BY_KEY["query_status"].opcode | 0x80 == STATUS_OPCODE
    assert COMMANDS_BY_KEY["query_sound_settings"].opcode | 0x80 == SOUND_SETTINGS_OPCODE
    # The set command is the query with bit 0x40 set.
    assert COMMANDS_BY_KEY["query_sound_settings"].opcode | 0x40 == (
        COMMANDS_BY_KEY["sound_settings"].opcode
    )


def test_direction_accepts_ints() -> None:
    assert direction_frame(2) == direction_frame(Direction.REVERSE)
    with pytest.raises(ValueError):
        direction_frame(3)


def test_parse_status_notification() -> None:
    parsed = parse_notification(bytes.fromhex("0081020C02030C0D"))
    assert isinstance(parsed, StatusUpdate)
    assert parsed.speed == 12
    assert parsed.direction is Direction.REVERSE
    assert parsed.lights is True
    assert parsed.bell is False
    assert parsed.as_dict() == {
        "speed": 12,
        "direction": "reverse",
        "lights": True,
        "bell": False,
    }

    parsed = parse_notification(bytes.fromhex("0081020301030C0F"))
    assert isinstance(parsed, StatusUpdate)
    assert parsed.speed == 3
    assert parsed.direction is Direction.FORWARD
    assert parsed.lights is True
    assert parsed.bell is True

    parsed = parse_notification(bytes.fromhex("0081020002030C09"))
    assert isinstance(parsed, StatusUpdate)
    assert parsed.lights is False
    assert parsed.bell is False


def test_parse_status_clamps_speed() -> None:
    parsed = parse_notification(bytes.fromhex("008102FF01030C09"))
    assert isinstance(parsed, StatusUpdate)
    assert parsed.speed == 31


def test_parse_sound_settings_for_all_channels() -> None:
    parsed = parse_notification(bytes.fromhex("0084000EFE020002010600"))
    assert isinstance(parsed, SoundSettings)
    assert parsed.volumes == {
        SoundChannel.HORN: 14,
        SoundChannel.BELL: 2,
        SoundChannel.SPEECH: 2,
        SoundChannel.ENGINE: 6,
    }
    assert parsed.pitches == {
        SoundChannel.HORN: -2,
        SoundChannel.BELL: 0,
        SoundChannel.SPEECH: 1,
        SoundChannel.ENGINE: 0,
    }
    assert parsed.as_dict() == {
        "volumes": {"horn": 14, "bell": 2, "speech": 2, "engine": 6},
        "pitches": {"horn": -2, "bell": 0, "speech": 1, "engine": 0},
    }


def test_parse_sound_settings_for_one_channel() -> None:
    parsed = parse_notification(bytes.fromhex("0084030A02"))
    assert isinstance(parsed, SoundSettings)
    assert parsed.volumes == {SoundChannel.SPEECH: 10}
    assert parsed.pitches == {SoundChannel.SPEECH: 2}


@pytest.mark.parametrize(
    "raw",
    [
        bytes.fromhex("00839404000101"),
        bytes.fromhex("00A3000000"),
        bytes.fromhex("0081"),
        bytes.fromhex("0081030C02030C0D"),  # status with an unknown subtype
        bytes.fromhex("00810200"),  # status cut short
        bytes.fromhex("0084"),  # sound settings without a channel
        bytes.fromhex("0084090A00"),  # channel that does not exist
        bytes.fromhex("008401"),  # one channel without values
        bytes.fromhex("0084000EFE0200"),  # all channels, cut short
        bytes.fromhex("0181020C02030C0D"),  # wrong header
        b"\x00",
        b"",
    ],
)
def test_parse_unknown_frames(raw: bytes) -> None:
    parsed = parse_notification(raw)
    assert isinstance(parsed, UnknownFrame)
    assert parsed.raw == raw
    assert parsed.opcode == (raw[1] if len(raw) > 1 else None)
    assert parsed.as_dict() is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("00 52 01", b"\x00\x52\x01"),
        ("0x52,0x01", b"\x52\x01"),
        ("52:01", b"\x52\x01"),
        ("5201", b"\x52\x01"),
        ("52", b"\x52"),
        ("5", b"\x05"),
        ("  ", b""),
    ],
)
def test_parse_hex_bytes(text: str, expected: bytes) -> None:
    assert parse_hex_bytes(text) == expected


@pytest.mark.parametrize("text", ["zz", "123", "100 01", "0x1ff", "5 zz"])
def test_parse_hex_bytes_rejects_garbage(text: str) -> None:
    with pytest.raises(ValueError):
        parse_hex_bytes(text)


def test_command_registry_is_consistent() -> None:
    assert len(COMMANDS_BY_KEY) == len(COMMANDS)
    assert len(COMMANDS_BY_OPCODE) == len(COMMANDS)
    assert COMMANDS_BY_KEY["speed"].opcode == 0x45
    assert COMMANDS_BY_KEY["smoke"].confidence is Confidence.EXPERIMENTAL
    assert COMMANDS_BY_OPCODE[0x4D].key == "announce"
    # Nothing is listed both as understood and as undecoded or risky.
    assert not set(COMMANDS_BY_OPCODE) & set(OBSERVED_UNDECODED_OPCODES)
    assert not set(COMMANDS_BY_OPCODE) & set(RISKY_OPCODES)
    assert 0x60 in RISKY_OPCODES


def test_local_name_parsing() -> None:
    info = LocalNameInfo.parse("LC-0-1-0429-754D")
    assert info is not None
    assert info.is_lionchief
    assert info.fields == ("0", "1", "0429", "754D")
    other = LocalNameInfo.parse("Something")
    assert other is not None
    assert not other.is_lionchief
    assert other.fields == ()
    assert LocalNameInfo.parse(None) is None


def test_device_identity_roundtrip() -> None:
    identity = DeviceIdentity(model_number="LC", firmware_revision="1.0")
    assert not identity.is_empty
    data = identity.as_dict()
    assert DeviceIdentity.from_dict({**data, "unexpected": 1}) == identity
    assert DeviceIdentity.from_dict(None) is None
    assert DeviceIdentity().is_empty


def test_train_state_as_dict() -> None:
    state = TrainState(speed=5, direction=Direction.REVERSE)
    state.sound_volumes[SoundChannel.HORN] = 3
    state.last_frame = bytes.fromhex("0081020501030C09")
    data = state.as_dict()
    assert data["speed"] == 5
    assert data["direction"] == "reverse"
    assert data["sound_volumes"] == {"horn": 3}
    assert data["last_frame"] == "00 81 02 05 01 03 0C 09"
    assert data["sound_pitches"] == {}
    assert data["last_status"] is None
    assert state.moving

    status = parse_notification(state.last_frame)
    assert isinstance(status, StatusUpdate)
    state.last_status = status
    state.sound_pitches[SoundChannel.ENGINE] = -1
    data = state.as_dict()
    assert data["last_status"] == {
        "speed": 5,
        "direction": "forward",
        "lights": False,
        "bell": False,
    }
    assert data["sound_pitches"] == {"engine": -1}
