"""Tests for the entity platforms."""

from __future__ import annotations

import asyncio
import dataclasses
from unittest.mock import patch

from bleak.exc import BleakError
from bleak_retry_connector import (
    BleakAbortedError,
    BleakNotFoundError,
    BleakOutOfConnectionSlotsError,
)
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNKNOWN,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest

from custom_components.lionchief.const import CONF_SYNC_STATE, DOMAIN
from custom_components.lionchief.entity import async_run_client_command
from custom_components.lionchief.lionchief_ble.models import Direction, SoundChannel
from custom_components.lionchief.lionchief_ble.protocol import (
    announce_frame,
    bell_frame,
    direction_frame,
    disconnect_frame,
    horn_frame,
    lights_frame,
    master_volume_frame,
    sound_pitch_frame,
    sound_volume_frame,
    speed_frame,
)
from custom_components.lionchief.profiles import DEFAULT_PROFILE
from custom_components.lionchief.sensor import SCAN_INTERVAL
from tests import ADDRESS, LIONCHIEF_SERVICE_UUIDS, NAME
from tests.bluetooth import inject_bluetooth_service_info_bleak, make_service_info
from tests.common import MockConfigEntry, async_fire_time_changed
from tests.conftest import TEST_OPTIONS
from tests.fake_ble import DEFAULT_ANSWERS, FakeConnector
from tests.helpers import entity_id

EXPECTED = {
    ("number", "speed", None, True),
    ("number", "master_volume", EntityCategory.CONFIG, True),
    ("number", "horn_volume", EntityCategory.CONFIG, True),
    ("number", "bell_volume", EntityCategory.CONFIG, True),
    ("number", "speech_volume", EntityCategory.CONFIG, True),
    ("number", "engine_volume", EntityCategory.CONFIG, True),
    ("select", "direction", None, True),
    ("select", "horn_pitch", EntityCategory.CONFIG, False),
    ("select", "bell_pitch", EntityCategory.CONFIG, False),
    ("select", "speech_pitch", EntityCategory.CONFIG, False),
    ("select", "engine_pitch", EntityCategory.CONFIG, False),
    ("switch", "bell", None, True),
    ("switch", "horn", None, True),
    ("light", "headlight", None, True),
    ("button", "stop", None, True),
    ("button", "horn_blast", None, True),
    ("button", "announce_random", None, True),
    ("button", "connect", EntityCategory.CONFIG, True),
    ("button", "disconnect", EntityCategory.CONFIG, True),
    *((("button", f"announcement_{i}", None, False)) for i in range(1, 7)),
    ("binary_sensor", "connected", EntityCategory.DIAGNOSTIC, True),
    ("sensor", "rssi", EntityCategory.DIAGNOSTIC, False),
    ("sensor", "adapter", EntityCategory.DIAGNOSTIC, False),
    ("sensor", "last_frame", EntityCategory.DIAGNOSTIC, False),
}


async def enable(hass: HomeAssistant, entry: MockConfigEntry, *entities: tuple[str, str]) -> None:
    """Enable entities that are disabled by default (this reloads the entry)."""
    registry = er.async_get(hass)
    for platform, key in entities:
        registry.async_update_entity(entity_id(hass, platform, key), disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


async def press(hass: HomeAssistant, key: str) -> None:
    """Press one of the locomotive's buttons."""
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: entity_id(hass, "button", key)}, blocking=True
    )


async def test_entities_registered(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, setup_entry.entry_id)
    found = {
        (
            e.domain,
            e.unique_id.removeprefix(f"{ADDRESS}_"),
            e.entity_category,
            e.disabled_by is None,
        )
        for e in entries
    }
    assert found == EXPECTED
    # No smoke switch for a first generation LionChief.
    assert registry.async_get_entity_id("switch", DOMAIN, f"{ADDRESS}_smoke") is None
    # Translated names are wired up (device name + entity name).
    for platform, key, name in (
        ("number", "speed", "Speed"),
        ("light", "headlight", "Headlight"),
        ("button", "announce_random", "Random announcement"),
        ("button", "connect", "Connect"),
    ):
        state = hass.states.get(entity_id(hass, platform, key))
        assert state.attributes["friendly_name"] == f"{NAME} {name}"


async def test_speed_and_direction(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    speed = entity_id(hass, "number", "speed")
    direction = entity_id(hass, "select", "direction")
    assert hass.states.get(speed).state == "0.0"
    assert hass.states.get(direction).state == "forward"

    await hass.services.async_call(
        "number", "set_value", {ATTR_ENTITY_ID: speed, "value": 12}, blocking=True
    )
    assert connector.client.writes == [speed_frame(12)]
    assert hass.states.get(speed).state == "12.0"
    assert hass.states.get(speed).attributes["max"] == 31

    await hass.services.async_call(
        "select", "select_option", {ATTR_ENTITY_ID: direction, "option": "reverse"}, blocking=True
    )
    assert connector.client.writes[-1] == direction_frame(Direction.REVERSE)
    assert hass.states.get(direction).state == "reverse"

    await press(hass, "stop")
    assert connector.client.writes[-1] == speed_frame(0)
    assert hass.states.get(speed).state == "0.0"


async def test_sounds_lights_and_volumes(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    bell = entity_id(hass, "switch", "bell")
    horn = entity_id(hass, "switch", "horn")
    light = entity_id(hass, "light", "headlight")
    assert hass.states.get(bell).state == STATE_UNKNOWN
    assert hass.states.get(light).state == STATE_UNKNOWN

    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: bell}, blocking=True)
    await hass.services.async_call("switch", "turn_off", {ATTR_ENTITY_ID: bell}, blocking=True)
    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: horn}, blocking=True)
    await hass.services.async_call("light", "turn_on", {ATTR_ENTITY_ID: light}, blocking=True)
    await hass.services.async_call("light", "turn_off", {ATTR_ENTITY_ID: light}, blocking=True)
    assert connector.client.writes == [
        bell_frame(True),
        bell_frame(False),
        horn_frame(True),
        lights_frame(True),
        lights_frame(False),
    ]
    assert hass.states.get(bell).state == STATE_OFF
    assert hass.states.get(horn).state == STATE_ON
    assert hass.states.get(light).state == STATE_OFF

    connector.client.writes.clear()
    for key, value in (("master_volume", 5), ("horn_volume", 9)):
        await hass.services.async_call(
            "number",
            "set_value",
            {ATTR_ENTITY_ID: entity_id(hass, "number", key), "value": value},
            blocking=True,
        )
    assert connector.client.writes == [
        master_volume_frame(5),
        sound_volume_frame(SoundChannel.HORN, 9),
    ]
    assert hass.states.get(entity_id(hass, "number", "horn_volume")).attributes["max"] == 15
    assert hass.states.get(entity_id(hass, "number", "master_volume")).attributes["max"] == 7


async def test_buttons(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    connected = entity_id(hass, "binary_sensor", "connected")
    await press(hass, "connect")
    assert connector.client.is_connected
    assert connector.client.writes == []
    assert hass.states.get(connected).state == STATE_ON

    await press(hass, "horn_blast")
    assert connector.client.writes == [horn_frame(True), horn_frame(False)]
    await press(hass, "announce_random")
    assert connector.client.writes[-1] == announce_frame(0)

    await press(hass, "disconnect")
    assert connector.client.writes[-1] == disconnect_frame()
    assert hass.states.get(connected).state == STATE_OFF


async def test_pitch_selects(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    keys = ("horn_pitch", "bell_pitch", "speech_pitch", "engine_pitch")
    await enable(hass, setup_entry, *(("select", key) for key in keys))
    channels = (SoundChannel.HORN, SoundChannel.BELL, SoundChannel.SPEECH, SoundChannel.ENGINE)
    for key, channel in zip(keys, channels, strict=True):
        pitch = entity_id(hass, "select", key)
        assert hass.states.get(pitch).state == STATE_UNKNOWN
        await hass.services.async_call(
            "select", "select_option", {ATTR_ENTITY_ID: pitch, "option": "low"}, blocking=True
        )
        assert connector.client.writes[-1] == sound_pitch_frame(channel, -1)
        assert hass.states.get(pitch).state == "low"


async def test_state_is_read_after_connecting(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    """With "read the state after connecting" on (the default), entities show the truth."""
    hass.config_entries.async_update_entry(
        setup_entry, options={**TEST_OPTIONS, CONF_SYNC_STATE: True}
    )
    await enable(hass, setup_entry, ("select", "horn_pitch"))
    connector.client_kwargs["answers"] = DEFAULT_ANSWERS
    await press(hass, "connect")
    await setup_entry.runtime_data.client.wait_until_synced()
    await hass.async_block_till_done()

    # Values from the locomotive's answers (see DEFAULT_ANSWERS).
    assert hass.states.get(entity_id(hass, "select", "direction")).state == "reverse"
    assert hass.states.get(entity_id(hass, "light", "headlight")).state == STATE_ON
    assert hass.states.get(entity_id(hass, "switch", "bell")).state == STATE_OFF
    assert hass.states.get(entity_id(hass, "number", "horn_volume")).state == "14.0"
    assert hass.states.get(entity_id(hass, "select", "horn_pitch")).state == "lowest"
    # The reported speed is never taken over (see docs/protocol.md).
    assert hass.states.get(entity_id(hass, "number", "speed")).state == "0.0"


async def test_diagnostic_sensors(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    await enable(
        hass, setup_entry, ("sensor", "rssi"), ("sensor", "adapter"), ("sensor", "last_frame")
    )
    rssi = entity_id(hass, "sensor", "rssi")
    adapter = entity_id(hass, "sensor", "adapter")
    assert hass.states.get(rssi).state == "-60"
    # The test advertisement comes from a source without a registered scanner.
    assert hass.states.get(adapter).state == "local"

    # Only the signal strength changed, so Home Assistant reports nothing; the
    # sensor picks the new value up when it is polled.
    inject_bluetooth_service_info_bleak(
        hass, make_service_info(ADDRESS, NAME, LIONCHIEF_SERVICE_UUIDS, rssi=-71)
    )
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + SCAN_INTERVAL)
    await hass.async_block_till_done()
    assert hass.states.get(rssi).state == "-71"

    # A connected locomotive stops advertising and Home Assistant forgets it;
    # the sensors keep the last advertisement instead of turning unknown.
    with patch(
        "custom_components.lionchief.sensor.bluetooth.async_last_service_info", return_value=None
    ):
        async_fire_time_changed(hass, dt_util.utcnow() + 2 * SCAN_INTERVAL)
        await hass.async_block_till_done()
    assert hass.states.get(rssi).state == "-71"
    assert hass.states.get(adapter).state == "local"

    last_frame = entity_id(hass, "sensor", "last_frame")
    assert hass.states.get(last_frame).state == STATE_UNKNOWN
    await setup_entry.runtime_data.client.connect()
    connector.client.simulate_notification(bytes.fromhex("0081020C02030C0D"))
    await hass.async_block_till_done()
    state = hass.states.get(last_frame)
    assert state.state == "00 81 02 0C 02 03 0C 0D"
    assert state.attributes["decoded"]["speed"] == 12
    # The reported speed is shown above but never taken over (see docs/protocol.md).
    assert hass.states.get(entity_id(hass, "number", "speed")).state == "0.0"
    assert hass.states.get(entity_id(hass, "select", "direction")).state == "reverse"
    assert hass.states.get(entity_id(hass, "light", "headlight")).state == STATE_ON
    assert hass.states.get(entity_id(hass, "switch", "bell")).state == STATE_OFF


async def test_command_failure_raises(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    connector.client_kwargs["fail_writes"] = True
    with pytest.raises(HomeAssistantError, match=r"Could not send the command to .*write failed"):
        await hass.services.async_call(
            "number",
            "set_value",
            {ATTR_ENTITY_ID: entity_id(hass, "number", "speed"), "value": 3},
            blocking=True,
        )
    assert hass.states.get(entity_id(hass, "number", "speed")).state == "0.0"


@pytest.mark.parametrize(
    ("error", "present", "message"),
    [
        (BleakOutOfConnectionSlotsError("full"), True, "is busy with other connections"),
        (BleakOutOfConnectionSlotsError("full"), False, "cannot be reached"),
        (BleakNotFoundError("gone"), True, "cannot be reached"),
        (BleakAbortedError("aborted"), True, "was interrupted"),
        (BleakError(), True, "Could not send the command to .*: BleakError"),
    ],
)
async def test_connection_errors_explain_what_to_do(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    connector: FakeConnector,
    error: BaseException,
    present: bool,
    message: str,
) -> None:
    for _ in range(3):  # BleakError is retried, the others are not
        connector.fail_next = error
    with (
        patch(
            "custom_components.lionchief.entity.bluetooth.async_address_present",
            return_value=present,
        ),
        pytest.raises(HomeAssistantError, match=message) as raised,
    ):
        await press(hass, "stop")
    assert raised.value.translation_placeholders["name"] == NAME


async def test_command_timeout_message(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    with pytest.raises(HomeAssistantError, match="did not respond in time"):
        await async_run_client_command(
            setup_entry.runtime_data.coordinator, lambda: asyncio.sleep(1), max_seconds=0.01
        )


async def test_setup_without_pitch_support(
    hass: HomeAssistant,
    enable_bluetooth: None,
    connector: FakeConnector,
    mock_config_entry: MockConfigEntry,
    service_info: BluetoothServiceInfoBleak,
) -> None:
    """A profile without pitch support gets no pitch selects."""
    mock_config_entry.add_to_hass(hass)
    inject_bluetooth_service_info_bleak(hass, service_info)
    no_pitch = dataclasses.replace(DEFAULT_PROFILE, supports_pitch=False)
    with patch("custom_components.lionchief.resolve_profile", return_value=no_pitch):
        assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("select", DOMAIN, f"{ADDRESS}_horn_pitch") is None
    assert registry.async_get_entity_id("select", DOMAIN, f"{ADDRESS}_direction") is not None
