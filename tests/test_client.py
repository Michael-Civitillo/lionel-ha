"""Tests for the LionChief BLE client using a fake bleak client."""

from __future__ import annotations

import asyncio

from bleak.exc import BleakError
import pytest

from custom_components.lionchief.lionchief_ble import client as client_module
from custom_components.lionchief.lionchief_ble.client import LionChiefClient
from custom_components.lionchief.lionchief_ble.exceptions import (
    CharacteristicMissingError,
    ClientStoppedError,
)
from custom_components.lionchief.lionchief_ble.models import (
    DeviceIdentity,
    Direction,
    SoundChannel,
    StatusUpdate,
    UnknownFrame,
)
from custom_components.lionchief.lionchief_ble.protocol import (
    announce_frame,
    bell_frame,
    disconnect_frame,
    frame_to_hex,
    horn_frame,
    lights_frame,
    master_volume_frame,
    smoke_frame,
    sound_pitch_frame,
    sound_volume_frame,
    speed_frame,
)
from tests import ADDRESS, NAME
from tests.bluetooth import generate_advertisement_data, generate_ble_device
from tests.fake_ble import FakeConnector


def make_client(**kwargs) -> LionChiefClient:
    device = generate_ble_device(ADDRESS, NAME)
    advertisement = generate_advertisement_data(local_name=NAME, rssi=-55)
    return LionChiefClient(device, advertisement, **kwargs)


@pytest.fixture(autouse=True)
def fast_reconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module, "RECONNECT_DELAY", 0.01)
    monkeypatch.setattr(client_module, "RECONNECT_MAX_DELAY", 0.02)
    monkeypatch.setattr(client_module, "BLEAK_BACKOFF_TIME", 0.001)


async def test_first_command_connects_and_writes(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=None)
    states = []
    client.register_callback(states.append)

    assert not client.is_connected
    assert client.rssi == -55
    await client.set_speed(10)

    assert client.is_connected
    assert connector.client.writes == [speed_frame(10)]
    assert client.state.speed == 10
    assert client.state.connected is True
    assert states  # callbacks fired for connected + speed
    assert client.identity == DeviceIdentity(
        model_number="LC-TEST",
        serial_number="SN123",
        firmware_revision="1.2.3",
        hardware_revision="HW1",
        software_revision="SW9",
        manufacturer_name="Lionel LLC",
    )


async def test_all_commands_encode_expected_frames(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=None)
    await client.set_direction(Direction.REVERSE)
    await client.set_bell(True)
    await client.set_horn(True)
    await client.set_lights(False)
    await client.set_smoke(True)
    await client.announce(2)
    await client.set_master_volume(3)
    await client.set_sound_volume(SoundChannel.HORN, 9)
    await client.set_sound_pitch(SoundChannel.HORN, 1)  # uses the known volume 9
    await client.set_sound_pitch(SoundChannel.BELL, -1)  # falls back to default volume
    await client.send_raw(0x63, 0x02)
    await client.send_frame(b"\x00\x45\x01\xba")

    assert connector.client.writes == [
        bytes.fromhex("004602B8"),
        bell_frame(True),
        horn_frame(True),
        lights_frame(False),
        smoke_frame(True),
        announce_frame(2),
        master_volume_frame(3),
        sound_volume_frame(SoundChannel.HORN, 9),
        sound_pitch_frame(SoundChannel.HORN, 1, volume=9),
        sound_pitch_frame(SoundChannel.BELL, -1),
        bytes.fromhex("0063029B"),
        bytes.fromhex("004501BA"),
    ]
    state = client.state
    assert state.direction is Direction.REVERSE
    assert state.bell is True
    assert state.horn is True
    assert state.lights is False
    assert state.smoke is True
    assert state.master_volume == 3
    assert state.sound_volumes == {SoundChannel.HORN: 9}
    assert state.sound_pitches == {SoundChannel.HORN: 1, SoundChannel.BELL: -1}


async def test_send_frame_rejects_short_frames(connector: FakeConnector) -> None:
    client = make_client()
    with pytest.raises(ValueError):
        await client.send_frame(b"\x00\x45")


async def test_horn_pulse(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=None)
    await client.horn_pulse(0.01)
    assert connector.client.writes == [horn_frame(True), horn_frame(False)]
    assert client.state.horn is False


async def test_idle_timeout_releases_only_when_stopped(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=0.05)
    await client.set_speed(5)
    await asyncio.sleep(0.12)
    assert client.is_connected, "must not release the locomotive while it is moving"

    await client.set_speed(0)
    await asyncio.sleep(0.12)
    assert not client.is_connected
    assert connector.client.writes[-1] == disconnect_frame()
    assert client.state.connected is False
    assert connector.client.disconnect_calls == 1

    # The next command reconnects transparently.
    await client.set_lights(True)
    assert client.is_connected
    assert len(connector.clients) == 2
    assert connector.client.writes == [lights_frame(True)]


async def test_always_connected_never_idles_out(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=0.02, always_connected=True)
    await client.set_speed(0)
    await asyncio.sleep(0.08)
    assert client.is_connected


async def test_expected_disconnect_does_not_warn_or_reconnect(
    connector: FakeConnector, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(idle_timeout=None, always_connected=True)
    await client.connect()
    await client.disconnect()
    assert connector.client.writes == [disconnect_frame()]
    assert not client.is_connected
    assert client.user_disconnected
    assert "Unexpectedly" not in caplog.text

    # Requests to reconnect are ignored until the user sends a command.
    client.async_request_connect()
    await asyncio.sleep(0.05)
    assert len(connector.clients) == 1

    await client.set_speed(1)
    assert client.is_connected
    assert len(connector.clients) == 2
    assert not client.user_disconnected


async def test_unexpected_disconnect_marks_stopped_and_resumes_speed(
    connector: FakeConnector, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(idle_timeout=None, resume_speed=True)
    await client.set_speed(7)
    connector.client.simulate_disconnect()

    assert "Unexpectedly disconnected while moving" in caplog.text
    assert client.state.speed == 0
    assert client.state.connected is False
    assert not client.is_connected

    await asyncio.sleep(0.1)
    assert len(connector.clients) == 2
    assert client.is_connected
    assert connector.client.writes == [speed_frame(7)]
    assert client.state.speed == 7


async def test_unexpected_disconnect_without_resume(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=None, resume_speed=False)
    await client.set_speed(7)
    connector.client.simulate_disconnect()
    await asyncio.sleep(0.1)
    assert len(connector.clients) == 2
    assert connector.client.writes == []
    assert client.state.speed == 0


async def test_unexpected_disconnect_while_stopped_on_demand(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=None)
    await client.set_speed(0)
    connector.client.simulate_disconnect()
    await asyncio.sleep(0.05)
    # Nothing to resume and not always-connected: stay disconnected until next command.
    assert len(connector.clients) == 1
    assert not client.is_connected


async def test_stale_disconnect_callback_is_ignored(
    connector: FakeConnector, caplog: pytest.LogCaptureFixture
) -> None:
    """A late callback from a replaced connection must not disturb the current one."""
    client = make_client(idle_timeout=None)
    await client.set_speed(6)
    old_bleak_client = connector.client
    await client.disconnect()
    await client.set_speed(6)
    assert len(connector.clients) == 2
    old_bleak_client.simulate_disconnect()
    assert client.is_connected
    assert client.state.speed == 6
    assert "Unexpectedly" not in caplog.text


async def test_always_connected_reconnects_with_backoff(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=None, always_connected=True)
    await client.connect()
    connector.fail_next = BleakError("boom")
    connector.client.simulate_disconnect()
    await asyncio.sleep(0.15)
    assert client.is_connected
    assert len(connector.clients) == 2


async def test_async_request_connect_when_always_connected(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=None, always_connected=True)
    client.async_request_connect()
    await asyncio.sleep(0.05)
    assert client.is_connected

    on_demand = make_client(idle_timeout=None)
    on_demand.async_request_connect()
    await asyncio.sleep(0.05)
    assert not on_demand.is_connected


async def test_notifications_update_state(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=None)
    frames = []
    client.register_frame_callback(lambda raw, parsed: frames.append((raw, parsed)))
    await client.connect()

    connector.client.simulate_notification(bytes.fromhex("0081020C02030C0D"))
    state = client.state
    assert state.speed == 12
    assert state.direction is Direction.REVERSE
    assert state.lights is True
    assert state.bell is False
    assert state.last_frame == bytes.fromhex("0081020C02030C0D")
    assert isinstance(state.last_status, StatusUpdate)

    connector.client.simulate_notification(bytes.fromhex("00A3000000"))
    assert state.speed == 12  # unknown frames do not touch the state
    assert len(frames) == 2
    assert isinstance(frames[1][1], UnknownFrame)
    assert client.frames == (
        bytes.fromhex("0081020C02030C0D"),
        bytes.fromhex("00A3000000"),
    )


async def test_callbacks_can_be_unregistered(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=None)
    calls = []
    unsubscribe = client.register_callback(lambda _state: calls.append(1))
    await client.set_speed(1)
    assert calls
    unsubscribe()
    count = len(calls)
    await client.set_speed(2)
    assert len(calls) == count


async def test_identity_read_once_and_callback(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=None)
    identities = []
    client.register_identity_callback(identities.append)
    await client.connect()
    assert len(identities) == 1
    reads = len(connector.client.reads)
    await client.disconnect()
    await client.connect()
    assert len(identities) == 1
    assert len(connector.clients[1].reads) == 0
    assert reads == 6


async def test_identity_without_device_information_service() -> None:
    fake = FakeConnector(has_device_info=False)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(client_module, "establish_connection", fake)
        client = make_client(idle_timeout=None)
        await client.connect()
    assert client.identity is not None
    assert client.identity.is_empty


async def test_identity_partial_read_failures() -> None:
    fake = FakeConnector(
        identity={client_module.CHAR_MODEL_NUMBER_UUID: b"Only model"},
    )
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(client_module, "establish_connection", fake)
        client = make_client(idle_timeout=None)
        await client.connect()
    assert client.identity is not None
    assert client.identity.model_number == "Only model"
    assert client.identity.serial_number is None


async def test_stored_identity_is_not_read_again(connector: FakeConnector) -> None:
    stored = DeviceIdentity(model_number="stored")
    client = make_client(idle_timeout=None, identity=stored)
    await client.connect()
    assert client.identity == stored
    assert connector.client.reads == []


async def test_missing_command_characteristic() -> None:
    fake = FakeConnector(has_command_char=False)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(client_module, "establish_connection", fake)
        client = make_client(idle_timeout=None)
        with pytest.raises(CharacteristicMissingError):
            await client.set_speed(1)
    assert fake.clients[0].clear_cache_calls == 1
    assert len(fake.clients) == 2
    assert not client.is_connected


async def test_missing_status_characteristic_is_tolerated() -> None:
    fake = FakeConnector(has_status_char=False)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(client_module, "establish_connection", fake)
        client = make_client(idle_timeout=None)
        await client.set_speed(1)
    assert fake.client.notify_handler is None
    assert fake.client.writes == [speed_frame(1)]


async def test_write_failure_disconnects_and_retries(connector: FakeConnector) -> None:
    connector.client_kwargs["fail_writes"] = True
    client = make_client(idle_timeout=None)
    with pytest.raises(BleakError):
        await client.set_speed(1)
    # Three attempts, each on a fresh connection.
    assert len(connector.clients) == client_module.DEFAULT_ATTEMPTS
    assert not client.is_connected


async def test_stop(connector: FakeConnector) -> None:
    client = make_client(idle_timeout=None)
    await client.set_speed(3)
    await client.stop()
    assert not client.is_connected
    assert connector.client.writes[-1] == disconnect_frame()
    with pytest.raises(ClientStoppedError):
        await client.set_speed(1)


async def test_set_ble_device_updates_rssi(connector: FakeConnector) -> None:
    client = make_client()
    updates = []
    client.register_callback(lambda state: updates.append(state.rssi))
    device = generate_ble_device(ADDRESS, NAME)
    client.set_ble_device_and_advertisement_data(
        device, generate_advertisement_data(local_name=NAME, rssi=-40)
    )
    assert client.rssi == -40
    assert updates == [-40]
    client.set_ble_device_and_advertisement_data(
        device, generate_advertisement_data(local_name=NAME, rssi=-40)
    )
    assert updates == [-40]  # unchanged RSSI does not fire callbacks


def test_frame_to_hex() -> None:
    assert frame_to_hex(b"\x00\x45\x10\xab") == "00 45 10 AB"
