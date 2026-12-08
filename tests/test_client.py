"""Tests for the LionChief BLE client using a fake bleak client.

The client never touches Home Assistant, so these tests only need asyncio. They
cover the connection lifecycle in detail because that is where a mistake means
a train that stops for no reason, a remote that is locked out, or a state that
no longer matches the locomotive.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Callable

from bleak.exc import BleakError
from bleak_retry_connector import (
    BleakAbortedError,
    BleakConnectionError,
    BleakNotFoundError,
    BleakOutOfConnectionSlotsError,
)
import pytest

from custom_components.lionchief.lionchief_ble import client as client_module
from custom_components.lionchief.lionchief_ble.client import LionChiefClient, describe_gatt
from custom_components.lionchief.lionchief_ble.const import (
    CHAR_MODEL_NUMBER_UUID,
    CHAR_SERIAL_NUMBER_UUID,
    COMMAND_CHAR_UUID,
    DEVICE_INFORMATION_SERVICE_UUID,
    SERVICE_UUID,
    STATUS_CHAR_UUID,
)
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
    sound_settings_query_frame,
    sound_volume_frame,
    speed_frame,
    status_query_frame,
)
from tests import ADDRESS, NAME
from tests.bluetooth import generate_advertisement_data, generate_ble_device
from tests.fake_ble import DEFAULT_ANSWERS, FakeConnector

ClientFactory = Callable[..., LionChiefClient]

STATUS_ANSWER = DEFAULT_ANSWERS[0x01]
SOUND_ANSWER = DEFAULT_ANSWERS[0x04]


@pytest.fixture(autouse=True)
def fast_timers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shrink the waits so the tests run in milliseconds."""
    monkeypatch.setattr(client_module, "RECONNECT_DELAY", 0.01)
    monkeypatch.setattr(client_module, "RECONNECT_MAX_DELAY", 0.02)
    monkeypatch.setattr(client_module, "RETRY_BACKOFF", 0.001)
    monkeypatch.setattr(client_module, "CONNECT_REQUEST_BACKOFF", 0.05)
    monkeypatch.setattr(client_module, "CONNECT_REQUEST_MAX_BACKOFF", 0.2)
    monkeypatch.setattr(client_module, "TEARDOWN_STEP_TIMEOUT", 0.2)
    monkeypatch.setattr(client_module, "STOP_TIMEOUT", 0.5)


@pytest.fixture
async def make_client() -> AsyncGenerator[ClientFactory]:
    """Return a factory for clients; every client is stopped after the test."""
    created: list[LionChiefClient] = []

    def _make(**kwargs: object) -> LionChiefClient:
        kwargs.setdefault("idle_timeout", None)
        device = generate_ble_device(ADDRESS, NAME)
        advertisement = generate_advertisement_data(local_name=NAME, rssi=-55)
        client = LionChiefClient(device, advertisement, **kwargs)  # type: ignore[arg-type]
        created.append(client)
        return client

    yield _make
    for client in created:
        await client.stop()


async def wait_for(condition: Callable[[], object], max_seconds: float = 2.0) -> None:
    """Wait until ``condition`` is true."""
    async with asyncio.timeout(max_seconds):
        while not condition():
            await asyncio.sleep(0.005)


def now() -> float:
    return asyncio.get_running_loop().time()


# ----------------------------------------------------------------------
# Commands
# ----------------------------------------------------------------------
async def test_first_command_connects_and_writes(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    states: list[tuple[bool, int]] = []
    client.register_callback(lambda state: states.append((state.connected, state.speed)))

    assert not client.is_connected
    assert client.rssi == -55
    assert client.supported is None
    assert client.gatt is None
    await client.set_speed(10)

    assert client.is_connected
    assert connector.client.writes == [speed_frame(10)]
    assert client.state.speed == 10
    assert client.state.connected is True
    assert states == [(True, 0), (True, 10)]
    assert client.supported is True

    # The Device Information service is read afterwards, in the background.
    await client.wait_until_synced()
    assert client.identity == DeviceIdentity(
        model_number="LC-TEST",
        serial_number="SN123",
        firmware_revision="1.2.3",
        hardware_revision="HW1",
        software_revision="SW9",
        manufacturer_name="Lionel LLC",
    )
    # Nothing but the command was written: state queries are opt-in.
    assert connector.client.writes == [speed_frame(10)]


async def test_gatt_table_is_recorded(connector: FakeConnector, make_client: ClientFactory) -> None:
    client = make_client()
    await client.connect()
    assert client.gatt is not None
    assert client.gatt[0] == {
        "uuid": SERVICE_UUID,
        "characteristics": [
            {"uuid": COMMAND_CHAR_UUID, "properties": ["write"]},
            {"uuid": STATUS_CHAR_UUID, "properties": ["notify"]},
        ],
    }
    assert client.gatt[1]["uuid"] == DEVICE_INFORMATION_SERVICE_UUID
    assert len(client.gatt[1]["characteristics"]) == 6


def test_describe_gatt_never_raises() -> None:
    assert describe_gatt(None) == []
    assert describe_gatt([object()]) == []


async def test_all_commands_encode_expected_frames(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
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
    assert await client.send_raw(0x63, 0x02) == bytes.fromhex("0063029B")
    await client.send_frame(b"\x00\x45\x01\xba")
    await client.stop_train()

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
        speed_frame(0),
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


async def test_invalid_values_fail_before_connecting(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    with pytest.raises(ValueError):
        await client.set_speed(32)
    with pytest.raises(ValueError):
        await client.set_sound_pitch(SoundChannel.HORN, 3)
    with pytest.raises(ValueError):
        await client.set_direction(5)
    with pytest.raises(ValueError):
        await client.send_frame(b"\x00")
    assert connector.calls == 0


async def test_horn_pulse(connector: FakeConnector, make_client: ClientFactory) -> None:
    client = make_client()
    await client.horn_pulse(0.01)
    assert connector.client.writes == [horn_frame(True), horn_frame(False)]
    assert client.state.horn is False


async def test_horn_is_switched_off_when_a_pulse_is_cancelled(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.02):
            await client.horn_pulse(5)
    assert connector.client.writes == [horn_frame(True), horn_frame(False)]


async def test_ones_complement_checksum_mode(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(checksum_mode="ones_complement")
    await client.set_speed(16)
    assert await client.send_raw(0x52, 0x01) == bytes.fromhex("005201AC")
    await client.send_frame(b"\x00\x45\x01\xba")  # raw frames are never touched
    await client.disconnect()
    assert connector.client.writes == [
        bytes.fromhex("004510AA"),
        bytes.fromhex("005201AC"),
        bytes.fromhex("004501BA"),
        bytes.fromhex("004B0000B4"),
    ]


async def test_no_checksum_mode(connector: FakeConnector, make_client: ClientFactory) -> None:
    client = make_client(checksum_mode="none")
    await client.set_speed(16)
    await client.disconnect()
    assert connector.client.writes == [bytes.fromhex("004510"), bytes.fromhex("004B0000")]


@pytest.mark.parametrize(
    ("mode", "response"),
    [("auto", None), ("with_response", True), ("without_response", False)],
)
async def test_write_modes(
    connector: FakeConnector, make_client: ClientFactory, mode: str, response: bool | None
) -> None:
    client = make_client(write_mode=mode)
    await client.set_bell(True)
    await client.disconnect()
    assert connector.client.write_responses == [response, response]


async def test_pitch_command_carries_the_volume_set_just_before(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    """Two commands sent at the same moment must not undo each other."""
    client = make_client()
    await client.connect()
    gate = connector.client.write_gate = asyncio.Event()
    volume = asyncio.create_task(client.set_sound_volume(SoundChannel.HORN, 3))
    await asyncio.sleep(0.01)  # the volume command is now being written
    pitch = asyncio.create_task(client.set_sound_pitch(SoundChannel.HORN, 1))
    await asyncio.sleep(0.01)
    gate.set()
    await asyncio.gather(volume, pitch)
    assert connector.client.writes == [
        sound_volume_frame(SoundChannel.HORN, 3),
        sound_pitch_frame(SoundChannel.HORN, 1, volume=3),
    ]


async def test_client_class_is_looked_up_when_connecting(
    connector: FakeConnector, make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Home Assistant swaps the class in after our module was imported."""
    sentinel = object()
    monkeypatch.setattr("bleak_retry_connector.BleakClientWithServiceCache", sentinel)
    client = make_client()
    await client.connect()
    assert connector.client_classes == [sentinel]


# ----------------------------------------------------------------------
# Idle release
# ----------------------------------------------------------------------
async def test_idle_timeout_releases_only_when_stopped(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(idle_timeout=0.05)
    await client.set_speed(5)
    await asyncio.sleep(0.15)
    assert client.is_connected, "must not release the locomotive while it is moving"

    await client.set_speed(0)
    await wait_for(lambda: not client.is_connected)
    assert connector.client.writes[-1] == disconnect_frame()
    assert client.state.connected is False
    assert connector.client.disconnect_calls == 1

    # The next command reconnects transparently.
    await client.set_lights(True)
    assert client.is_connected
    assert len(connector.clients) == 2
    assert connector.client.writes == [lights_frame(True)]


async def test_idle_period_starts_when_the_command_is_done(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    """A slow connection must not use up the idle time."""
    client = make_client(idle_timeout=0.2)
    connector.gate = asyncio.Event()
    command = asyncio.create_task(client.set_lights(True))
    await asyncio.sleep(0.3)  # connecting takes longer than the idle timeout
    connector.gate.set()
    await command
    done_at = now()
    await asyncio.sleep(0.1)
    assert client.is_connected
    await wait_for(lambda: not client.is_connected)
    assert now() - done_at >= 0.18


async def test_idle_timer_firing_during_a_command_does_not_release(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(idle_timeout=0.1)
    await client.connect()
    gate = connector.client.write_gate = asyncio.Event()
    command = asyncio.create_task(client.set_bell(True))
    await asyncio.sleep(0.2)  # the idle timer fires while the write is pending
    gate.set()
    await command
    await asyncio.sleep(0.03)
    assert client.is_connected, "released right after a command"
    assert connector.client.writes == [bell_frame(True)]
    await wait_for(lambda: not client.is_connected)


async def test_always_connected_never_idles_out(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(idle_timeout=0.02, always_connected=True)
    await client.set_speed(0)
    await asyncio.sleep(0.08)
    assert client.is_connected


async def test_configure_applies_settings_to_a_live_connection(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(idle_timeout=0.05)
    await client.connect()

    client.configure(idle_timeout=0.05, always_connected=True)
    await asyncio.sleep(0.15)
    assert client.is_connected
    assert client.always_connected

    client.configure(idle_timeout=0.05, checksum_mode="none", send_disconnect_notice=False)
    await wait_for(lambda: not client.is_connected)
    assert connector.client.writes == []  # released without the notice
    assert connector.client.disconnect_calls == 1

    await client.set_speed(1)
    assert connector.client.writes == [bytes.fromhex("004501")]


async def test_disconnect_marks_the_train_stopped(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    """A released locomotive stops and goes quiet; the state must say so."""
    client = make_client()
    await client.set_speed(9)
    await client.set_horn(True)
    states: list[tuple[bool, int, bool | None]] = []
    client.register_callback(lambda s: states.append((s.connected, s.speed, s.horn)))

    await client.disconnect()

    assert states == [(False, 0, False)]
    assert client.user_disconnected
    assert connector.client.writes[-1] == disconnect_frame()


async def test_idle_release_marks_the_train_released(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(idle_timeout=0.03)
    await client.set_horn(True)
    await wait_for(lambda: not client.is_connected)
    assert client.state.connected is False
    assert client.state.horn is False
    assert not client.user_disconnected


async def test_expected_disconnect_does_not_warn_or_reconnect(
    connector: FakeConnector, make_client: ClientFactory, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(always_connected=True)
    await client.connect()
    await client.disconnect()
    assert connector.client.writes == [disconnect_frame()]
    assert not client.is_connected
    assert client.user_disconnected
    assert "Unexpectedly" not in caplog.text

    # Requests to reconnect are ignored until the user sends a command.
    client.async_request_connect(reset_backoff=True)
    await asyncio.sleep(0.05)
    assert len(connector.clients) == 1

    await client.set_speed(1)
    assert client.is_connected
    assert len(connector.clients) == 2
    assert not client.user_disconnected


async def test_disconnect_waits_for_a_command_in_progress(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    await client.connect()
    gate = connector.client.write_gate = asyncio.Event()
    command = asyncio.create_task(client.set_bell(True))
    await asyncio.sleep(0.01)
    disconnect = asyncio.create_task(client.disconnect())
    await asyncio.sleep(0.01)
    assert client.is_connected  # the command is still being written
    gate.set()
    await asyncio.gather(command, disconnect)
    assert not client.is_connected
    assert client.user_disconnected
    assert connector.client.writes == [bell_frame(True), disconnect_frame()]
    assert len(connector.clients) == 1


# ----------------------------------------------------------------------
# Lost links
# ----------------------------------------------------------------------
async def test_unexpected_disconnect_marks_stopped_and_resumes_speed(
    connector: FakeConnector, make_client: ClientFactory, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(resume_speed=True)
    await client.set_speed(7)
    connector.client.simulate_disconnect()

    assert "Unexpectedly disconnected while moving" in caplog.text
    assert client.state.speed == 0
    assert client.state.connected is False
    assert not client.is_connected

    await wait_for(lambda: client.state.speed == 7)
    assert len(connector.clients) == 2
    assert client.is_connected
    assert connector.client.writes == [speed_frame(7)]


async def test_unexpected_disconnect_without_resume(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(resume_speed=False)
    await client.set_speed(7)
    connector.client.simulate_disconnect()
    await wait_for(lambda: client.is_connected)
    await asyncio.sleep(0.03)
    assert len(connector.clients) == 2
    assert connector.client.writes == []
    assert client.state.speed == 0


async def test_unexpected_disconnect_while_stopped_on_demand(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    await client.set_speed(0)
    connector.client.simulate_disconnect()
    await asyncio.sleep(0.05)
    # Nothing to resume and not always-connected: stay disconnected until next command.
    assert len(connector.clients) == 1
    assert not client.is_connected


async def test_stop_after_a_drop_cancels_the_pending_resume(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    """Pressing Stop while the link is being restored must leave the train stopped."""
    client = make_client(resume_speed=True)
    await client.set_speed(7)
    connector.gate = asyncio.Event()  # the reconnect hangs for now
    connector.client.simulate_disconnect()
    await wait_for(lambda: connector.calls == 2)
    stop = asyncio.create_task(client.set_speed(0))
    await asyncio.sleep(0.01)
    connector.gate.set()
    await stop
    await asyncio.sleep(0.05)
    assert connector.client.writes == [speed_frame(0)]
    assert client.state.speed == 0


async def test_resume_is_forgotten_when_reconnecting_fails(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    """A train must not start moving long after the link was lost."""
    client = make_client(resume_speed=True)
    await client.set_speed(7)
    connector.failures.append(BleakNotFoundError("gone"))
    connector.client.simulate_disconnect()
    await wait_for(lambda: connector.calls == 2)
    await asyncio.sleep(0.05)

    await client.set_lights(True)
    await asyncio.sleep(0.05)
    assert connector.client.writes == [lights_frame(True)]
    assert client.state.speed == 0


async def test_stale_disconnect_callback_is_ignored(
    connector: FakeConnector, make_client: ClientFactory, caplog: pytest.LogCaptureFixture
) -> None:
    """A late callback from a replaced connection must not disturb the current one."""
    client = make_client()
    await client.set_speed(6)
    old_bleak_client = connector.client
    await client.disconnect()
    await client.set_speed(6)
    assert len(connector.clients) == 2
    old_bleak_client.simulate_disconnect()
    assert client.is_connected
    assert client.state.speed == 6
    assert "Unexpectedly" not in caplog.text


async def test_link_lost_during_setup_is_retried(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    connector.next_client_kwargs.append({"drop_on_notify": True})
    client = make_client()
    await client.set_speed(3)
    assert len(connector.clients) == 2
    assert connector.clients[0].writes == []
    assert connector.client.writes == [speed_frame(3)]
    assert client.is_connected
    assert client.state.connected is True


async def test_always_connected_reconnects_with_backoff(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(always_connected=True)
    await client.connect()
    connector.failures.append(BleakError("boom"))
    connector.client.simulate_disconnect()
    await wait_for(lambda: client.is_connected)
    assert len(connector.clients) == 2
    assert connector.calls == 3


async def test_reconnecting_survives_unexpected_errors(
    connector: FakeConnector, make_client: ClientFactory, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(always_connected=True)
    await client.connect()
    connector.failures.append(RuntimeError("bluetooth service restarted"))
    connector.client.simulate_disconnect()
    await wait_for(lambda: client.is_connected)
    assert "bluetooth service restarted" in caplog.text
    assert len(connector.clients) == 2


async def test_request_connect_only_in_always_connected_mode(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(always_connected=True)
    client.async_request_connect()
    await wait_for(lambda: client.is_connected)

    on_demand = make_client()
    on_demand.async_request_connect()
    await asyncio.sleep(0.05)
    assert not on_demand.is_connected


async def test_request_connect_backs_off_after_a_failure(
    connector: FakeConnector, make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_module, "CONNECT_REQUEST_BACKOFF", 30)
    monkeypatch.setattr(client_module, "CONNECT_REQUEST_MAX_BACKOFF", 30)
    client = make_client(always_connected=True)
    connector.failures.append(BleakNotFoundError("away"))
    client.async_request_connect()
    await wait_for(lambda: connector.calls == 1)
    await asyncio.sleep(0.03)

    client.async_request_connect()  # ignored: the last attempt just failed
    await asyncio.sleep(0.05)
    assert connector.calls == 1

    client.async_request_connect(reset_backoff=True)  # the locomotive reappeared
    await wait_for(lambda: client.is_connected)
    assert connector.calls == 2


async def test_sighting_wakes_a_waiting_reconnect(
    connector: FakeConnector, make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_module, "RECONNECT_DELAY", 30)
    monkeypatch.setattr(client_module, "RECONNECT_MAX_DELAY", 30)
    client = make_client(always_connected=True)
    await client.connect()
    connector.client.simulate_disconnect()  # the reconnect now waits 30 seconds
    await asyncio.sleep(0.03)
    assert connector.calls == 1

    client.async_request_connect(reset_backoff=True)
    await wait_for(lambda: client.is_connected)


# ----------------------------------------------------------------------
# Failing connections and writes
# ----------------------------------------------------------------------
async def test_failed_write_is_retried_on_the_same_link(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    """Dropping the link because of one bad write would stop a moving train."""
    client = make_client()
    await client.set_speed(8)
    connector.client.write_errors.append(BleakError("busy"))
    await client.set_bell(True)
    assert len(connector.clients) == 1
    assert connector.client.disconnect_calls == 0
    assert connector.client.writes == [speed_frame(8), bell_frame(True)]
    assert client.state.speed == 8


async def test_write_that_keeps_failing_leaves_link_and_state_alone(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    await client.set_speed(8)
    connector.client.fail_writes = True
    with pytest.raises(BleakError):
        await client.set_bell(True)
    assert client.is_connected
    assert len(connector.clients) == 1
    assert client.state.speed == 8
    assert client.state.bell is None  # never confirmed, so never recorded


async def test_write_on_a_dead_link_reconnects(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    await client.set_speed(8)
    connector.client.drop_on_write = True
    await client.set_bell(True)
    await asyncio.sleep(0.05)
    assert len(connector.clients) == 2
    assert connector.client.writes == [bell_frame(True)]
    assert client.state.speed == 0  # the train stopped when the link dropped
    assert client.state.bell is True


async def test_silent_link_is_dropped_after_the_last_try(
    connector: FakeConnector, make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_module, "WRITE_TIMEOUT", 0.02)
    client = make_client()
    await client.set_speed(8)
    first = connector.client
    first.write_gate = asyncio.Event()  # writes hang from now on
    with pytest.raises(TimeoutError):
        await client.set_bell(True)
    assert not client.is_connected
    assert first.disconnect_calls == 1
    assert client.state.speed == 0
    assert client.state.connected is False

    # The next command starts over on a new connection.
    await client.set_bell(True)
    assert len(connector.clients) == 2
    assert connector.client.writes == [bell_frame(True)]
    first.write_gate.set()


@pytest.mark.parametrize(
    "error",
    [
        BleakNotFoundError("not found"),
        BleakOutOfConnectionSlotsError("no slots"),
        BleakAbortedError("aborted"),
        BleakConnectionError("failed"),
    ],
)
async def test_connect_errors_that_were_already_retried_fail_fast(
    connector: FakeConnector, make_client: ClientFactory, error: Exception
) -> None:
    """establish_connection retries by itself; doing it again only delays the error."""
    connector.failures.append(error)
    client = make_client()
    with pytest.raises(type(error)):
        await client.set_speed(1)
    assert connector.calls == 1
    assert not client.is_connected
    assert client.state.speed == 0


async def test_transient_connect_error_is_retried(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    connector.failures.append(BleakError("le-connection-abort-by-local"))
    client = make_client()
    await client.set_speed(1)
    assert connector.calls == 2
    assert connector.client.writes == [speed_frame(1)]


async def test_missing_command_characteristic(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    connector.client_kwargs["has_command_char"] = False
    client = make_client()
    with pytest.raises(CharacteristicMissingError):
        await client.set_speed(1)
    # The cached services were cleared once in case they were stale.
    assert connector.clients[0].clear_cache_calls == 1
    assert len(connector.clients) == 2
    assert all(fake.disconnect_calls == 1 for fake in connector.clients)
    assert not client.is_connected
    assert client.supported is False
    assert client.gatt is not None  # what the device offers instead is kept for diagnostics


async def test_missing_status_characteristic_is_tolerated(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    connector.client_kwargs["has_status_char"] = False
    client = make_client(sync_state=True)
    await client.set_speed(1)
    await client.wait_until_synced()
    assert connector.client.notify_handler is None
    # No point in asking when the answers cannot be heard.
    assert connector.client.writes == [speed_frame(1)]


async def test_failed_subscription_is_tolerated(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    connector.client_kwargs["notify_error"] = BleakError("notifications not permitted")
    client = make_client()
    await client.set_speed(1)
    assert client.is_connected
    assert connector.client.writes == [speed_frame(1)]


# ----------------------------------------------------------------------
# Callers that give up
# ----------------------------------------------------------------------
async def test_cancelled_disconnect_still_closes_the_link(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    await client.set_speed(4)
    bleak_client = connector.client
    bleak_client.disconnect_gate = asyncio.Event()  # closing the link is slow
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await client.disconnect()
    bleak_client.disconnect_gate.set()
    await wait_for(lambda: not bleak_client.is_connected)
    assert not client.is_connected
    assert client.state.speed == 0

    await client.set_speed(2)
    assert len(connector.clients) == 2
    assert client.is_connected


async def test_cancelled_setup_closes_the_half_open_link(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    connector.next_client_kwargs.append({"notify_gate": asyncio.Event()})
    client = make_client()
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await client.set_speed(1)
    await wait_for(lambda: not connector.clients[0].is_connected)
    assert not client.is_connected
    assert connector.clients[0].disconnect_calls == 1

    await client.set_speed(1)
    assert len(connector.clients) == 2
    assert connector.client.writes == [speed_frame(1)]


async def test_stop_while_connecting_closes_the_new_link(
    connector: FakeConnector, make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_module, "STOP_TIMEOUT", 0.05)
    connector.gate = asyncio.Event()
    client = make_client()
    command = asyncio.create_task(client.set_speed(1))
    await asyncio.sleep(0.01)
    await client.stop()  # gives up waiting for the connection attempt
    connector.gate.set()
    with pytest.raises(ClientStoppedError):
        await command
    await wait_for(lambda: bool(connector.clients) and not connector.client.is_connected)
    assert not client.is_connected
    assert connector.client.writes == []


async def test_stop(connector: FakeConnector, make_client: ClientFactory) -> None:
    client = make_client(idle_timeout=30)
    await client.set_speed(3)
    await client.stop()
    assert not client.is_connected
    assert connector.client.writes[-1] == disconnect_frame()
    assert client.state.speed == 0
    with pytest.raises(ClientStoppedError):
        await client.set_speed(1)
    client.async_request_connect()
    await asyncio.sleep(0.03)
    assert len(connector.clients) == 1


async def test_unexpected_background_errors_are_logged(
    connector: FakeConnector, make_client: ClientFactory, caplog: pytest.LogCaptureFixture
) -> None:
    connector.client_kwargs["disconnect_error"] = RuntimeError("adapter exploded")
    client = make_client(idle_timeout=0.02)
    await client.connect()
    await wait_for(lambda: "Unexpected error in background task" in caplog.text)
    assert "adapter exploded" in caplog.text
    assert client.state.connected is False  # the state is cleaned up regardless


# ----------------------------------------------------------------------
# State reported by the locomotive
# ----------------------------------------------------------------------
async def test_sync_state_asks_after_connecting(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    connector.client_kwargs["answers"] = dict(DEFAULT_ANSWERS)
    client = make_client(sync_state=True)
    await client.set_speed(5)
    await client.wait_until_synced()
    await asyncio.sleep(0.01)  # let the last answer arrive

    assert connector.client.writes == [
        speed_frame(5),
        status_query_frame(),
        sound_settings_query_frame(),
    ]
    state = client.state
    assert state.direction is Direction.REVERSE
    assert state.lights is True
    assert state.bell is False
    assert state.sound_volumes == {
        SoundChannel.HORN: 14,
        SoundChannel.BELL: 2,
        SoundChannel.SPEECH: 2,
        SoundChannel.ENGINE: 6,
    }
    assert state.sound_pitches == {
        SoundChannel.HORN: -2,
        SoundChannel.BELL: 0,
        SoundChannel.SPEECH: 1,
        SoundChannel.ENGINE: 0,
    }
    # The speed is ours: the reported value is only kept for reference.
    assert state.speed == 5
    assert state.last_status is not None
    assert state.last_status.speed == 0


async def test_reported_speed_is_never_taken_over(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    """A wrong "moving" would keep the idle release from ever happening."""
    client = make_client(idle_timeout=0.05)
    await client.connect()
    connector.client.simulate_notification(bytes.fromhex("0081020C02030C0D"))
    assert client.state.speed == 0
    assert client.state.last_status is not None
    assert client.state.last_status.speed == 12
    await wait_for(lambda: not client.is_connected)


async def test_late_answer_does_not_override_a_newer_command(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    await client.connect()
    await client.query_state()  # asked before the commands below
    await client.set_lights(False)
    await client.set_direction(Direction.FORWARD)
    await client.set_sound_volume(SoundChannel.HORN, 5)

    connector.client.simulate_notification(STATUS_ANSWER)  # reverse, headlight on, bell off
    connector.client.simulate_notification(SOUND_ANSWER)  # horn volume 14, pitch -2

    state = client.state
    assert state.lights is False
    assert state.direction is Direction.FORWARD
    assert state.bell is False  # not commanded since, so the answer is used
    assert state.sound_volumes[SoundChannel.HORN] == 5
    assert state.sound_volumes[SoundChannel.BELL] == 2
    assert state.sound_pitches[SoundChannel.HORN] == -2


async def test_frames_nobody_asked_for_update_the_state(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    await client.set_lights(False)
    states: list[bool | None] = []
    client.register_callback(lambda state: states.append(state.lights))
    connector.client.simulate_notification(STATUS_ANSWER)
    assert client.state.lights is True
    assert states == [True]
    # The same frame again changes nothing and fires nothing.
    connector.client.simulate_notification(STATUS_ANSWER)
    assert states == [True]


async def test_notifications_are_recorded(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    frames: list[tuple[bytes, object]] = []
    client.register_frame_callback(lambda raw, parsed: frames.append((raw, parsed)))
    await client.connect()

    connector.client.simulate_notification(bytes.fromhex("0081020C02030C0D"))
    state = client.state
    assert state.direction is Direction.REVERSE
    assert state.lights is True
    assert state.bell is False
    assert state.last_frame == bytes.fromhex("0081020C02030C0D")
    assert isinstance(state.last_status, StatusUpdate)

    connector.client.simulate_notification(bytes.fromhex("00A3000000"))
    assert state.direction is Direction.REVERSE  # unknown frames do not touch the state
    assert state.last_frame == bytes.fromhex("00A3000000")
    assert len(frames) == 2
    assert isinstance(frames[0][1], StatusUpdate)
    assert isinstance(frames[1][1], UnknownFrame)
    assert client.frames == (
        bytes.fromhex("0081020C02030C0D"),
        bytes.fromhex("00A3000000"),
    )


async def test_answers_from_an_earlier_connection_do_not_count_as_asked_for(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    await client.connect()
    await client.query_state()
    await client.disconnect()
    await client.set_lights(False)
    # Nobody asked on this connection, so this is news and wins.
    connector.client.simulate_notification(STATUS_ANSWER)
    assert client.state.lights is True


# ----------------------------------------------------------------------
# Device identity
# ----------------------------------------------------------------------
async def test_identity_read_once_and_callback(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    identities: list[DeviceIdentity] = []
    client.register_identity_callback(identities.append)
    await client.connect()
    await client.wait_until_synced()
    assert len(identities) == 1
    assert len(connector.client.reads) == 6

    await client.disconnect()
    await client.connect()
    await client.wait_until_synced()
    assert len(identities) == 1
    assert connector.client.reads == []


async def test_identity_without_device_information_service(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    connector.client_kwargs["has_device_info"] = False
    client = make_client()
    await client.connect()
    await client.wait_until_synced()
    assert client.identity is not None
    assert client.identity.is_empty


async def test_partial_identity_is_retried_then_accepted(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    """The identity is stored for good, so one failed read must not make it incomplete."""
    connector.client_kwargs["identity"] = {
        CHAR_MODEL_NUMBER_UUID: b"Only model",
        CHAR_SERIAL_NUMBER_UUID: None,  # exists, but cannot be read
    }
    client = make_client()
    for _ in range(client_module.MAX_IDENTITY_ATTEMPTS - 1):
        await client.connect()
        await client.wait_until_synced()
        assert client.identity is None
        await client.disconnect()

    await client.connect()
    await client.wait_until_synced()
    assert client.identity == DeviceIdentity(model_number="Only model")

    await client.disconnect()
    await client.connect()
    await client.wait_until_synced()
    assert connector.client.reads == []


async def test_unreadable_identity_is_given_up_on(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    connector.client_kwargs["identity"] = {CHAR_MODEL_NUMBER_UUID: None}
    client = make_client()
    for _ in range(client_module.MAX_IDENTITY_ATTEMPTS + 1):
        await client.connect()
        await client.wait_until_synced()
        await client.disconnect()
    assert client.identity is None
    assert [len(fake.reads) for fake in connector.clients] == [1, 1, 1, 0]


async def test_stored_identity_is_not_read_again(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    stored = DeviceIdentity(model_number="stored")
    client = make_client(identity=stored, sync_state=True)
    await client.connect()
    await client.wait_until_synced()
    assert client.identity == stored
    assert connector.client.reads == []
    assert connector.client.writes == [status_query_frame(), sound_settings_query_frame()]


async def test_hanging_identity_reads_do_not_block_commands(
    connector: FakeConnector, make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_module, "IDENTITY_READ_TIMEOUT", 0.05)
    connector.client_kwargs["read_gate"] = asyncio.Event()
    client = make_client()
    started = now()
    await client.set_speed(1)  # does not wait for the identity
    await client.set_bell(True)  # waits for one read to time out at most
    assert now() - started < 0.5
    await client.wait_until_synced()
    assert client.identity is None
    assert connector.client.writes == [speed_frame(1), bell_frame(True)]


async def test_wait_until_synced_without_a_connection(make_client: ClientFactory) -> None:
    await make_client().wait_until_synced()


# ----------------------------------------------------------------------
# Callbacks
# ----------------------------------------------------------------------
async def test_callbacks_can_be_unregistered(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    calls: list[str] = []
    unsubscribers = [
        client.register_callback(lambda _state: calls.append("state")),
        client.register_frame_callback(lambda _raw, _parsed: calls.append("frame")),
        client.register_identity_callback(lambda _identity: calls.append("identity")),
    ]
    await client.set_speed(1)
    await client.wait_until_synced()
    connector.client.simulate_notification(b"\x00\xa3\x00")
    assert {"state", "frame", "identity"} <= set(calls)

    for unsubscribe in unsubscribers:
        unsubscribe()
        unsubscribe()  # harmless when called twice
    calls.clear()
    await client.set_speed(2)
    connector.client.simulate_notification(b"\x00\xa3\x01")
    assert calls == []


async def test_callback_errors_are_contained(
    connector: FakeConnector, make_client: ClientFactory, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client()
    client.register_callback(lambda _state: 1 / 0)
    client.register_frame_callback(lambda _raw, _parsed: 1 / 0)
    client.register_identity_callback(lambda _identity: 1 / 0)
    await client.set_speed(1)
    await client.wait_until_synced()
    connector.client.simulate_notification(b"\x00\xa3\x00")
    assert client.state.speed == 1
    assert client.identity is not None
    for kind in ("state", "frame", "identity"):
        assert f"Error in {kind} callback" in caplog.text


async def test_advertisements_update_rssi_without_firing_callbacks(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client()
    updates: list[int | None] = []
    client.register_callback(lambda state: updates.append(state.rssi))
    device = generate_ble_device(ADDRESS, "Renamed")
    client.set_ble_device_and_advertisement_data(
        device, generate_advertisement_data(local_name=NAME, rssi=-40)
    )
    assert client.rssi == -40
    assert client.name == "Renamed"
    assert updates == []  # signal strength is not locomotive state
    client.set_ble_device_and_advertisement_data(device, None)
    assert client.rssi == -40


def test_frame_to_hex() -> None:
    assert frame_to_hex(b"\x00\x45\x10\xab") == "00 45 10 AB"


# ----------------------------------------------------------------------
# Corner cases of the connection lifecycle
# ----------------------------------------------------------------------
async def test_client_without_an_advertisement(connector: FakeConnector) -> None:
    """The command line tool and set-ups without a sighting have no advertisement."""
    client = LionChiefClient(generate_ble_device(ADDRESS, None), idle_timeout=None)
    assert client.rssi is None
    assert client.name == ADDRESS
    await client.set_speed(1)
    assert connector.client.writes == [speed_frame(1)]
    await client.stop()


async def test_disconnect_cancels_a_pending_reconnect(
    connector: FakeConnector, make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_module, "RECONNECT_DELAY", 0.05)
    client = make_client(always_connected=True, resume_speed=True)
    await client.set_speed(5)
    connector.client.simulate_disconnect()  # a reconnect is now waiting to start
    await client.disconnect()
    await asyncio.sleep(0.15)
    assert connector.calls == 1
    assert not client.is_connected

    # The speed that was waiting to be resumed is forgotten as well.
    await client.set_lights(True)
    await asyncio.sleep(0.05)
    assert connector.client.writes == [lights_frame(True)]


async def test_link_lost_while_disconnecting_is_not_reconnected(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(always_connected=True)
    await client.connect()
    gate = connector.client.write_gate = asyncio.Event()
    command = asyncio.create_task(client.set_bell(True))
    await asyncio.sleep(0.01)
    disconnect = asyncio.create_task(client.disconnect())  # waits for the command
    await asyncio.sleep(0.01)
    connector.client.drop_on_write = True
    gate.set()
    with pytest.raises(BleakError):
        # The link is gone and the user asked to disconnect: no new connection.
        await command
    await disconnect
    await asyncio.sleep(0.05)
    assert connector.calls == 1
    assert not client.is_connected


async def test_failed_resume_is_tolerated(
    connector: FakeConnector, make_client: ClientFactory, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(resume_speed=True)
    await client.set_speed(7)
    connector.next_client_kwargs.append({"fail_writes": True})
    connector.client.simulate_disconnect()
    await wait_for(lambda: len(connector.clients) == 2)
    await asyncio.sleep(0.05)
    assert client.state.speed == 0
    assert client.is_connected
    assert "Unexpected error" not in caplog.text


async def test_failed_state_query_is_tolerated(
    connector: FakeConnector, make_client: ClientFactory, caplog: pytest.LogCaptureFixture
) -> None:
    connector.client_kwargs["write_errors"] = [BleakError("not permitted")]
    client = make_client(sync_state=True)
    await client.connect()
    await client.wait_until_synced()
    assert connector.client.writes == []  # the first query failed, the second is skipped
    assert client.identity is not None  # the identity is still read
    assert client.is_connected
    assert "Unexpected error" not in caplog.text


async def test_state_is_not_queried_on_a_link_that_is_gone(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(sync_state=True)
    await client.connect()
    first = connector.client
    first.simulate_disconnect()  # before the housekeeping got to run
    await client.wait_until_synced()
    assert first.writes == []
    assert first.reads == []


async def test_disabling_the_idle_timeout_keeps_the_link(
    connector: FakeConnector, make_client: ClientFactory
) -> None:
    client = make_client(idle_timeout=0.03)
    await client.connect()
    client.configure(idle_timeout=None)
    await asyncio.sleep(0.1)
    assert client.is_connected
