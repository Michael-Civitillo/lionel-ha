"""Tests for setup, unload, option changes and lifecycle."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

from bleak_retry_connector import BleakNotFoundError
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_ADDRESS,
    EVENT_HOMEASSISTANT_STOP,
    STATE_OFF,
    STATE_UNAVAILABLE,
)
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest

from custom_components.lionchief.const import (
    CONF_ALWAYS_CONNECTED,
    CONF_ANNOUNCEMENT_COUNT,
    CONF_IDENTITY,
    CONF_IDLE_TIMEOUT,
    CONF_LOCAL_NAME,
    CONF_LOCOMOTIVE_TYPE,
    CONF_RESUME_SPEED,
    CONF_WRITE_MODE,
    DOMAIN,
    ISSUE_UNSUPPORTED_DEVICE,
)
from custom_components.lionchief.coordinator import PRESENCE_INTERVAL
from custom_components.lionchief.lionchief_ble.protocol import disconnect_frame, speed_frame
from tests import ADDRESS, NAME
from tests.bluetooth import inject_bluetooth_service_info_bleak
from tests.common import MockConfigEntry, async_fire_time_changed
from tests.fake_ble import FakeConnector
from tests.helpers import device_entry, entity_id, wait_for


async def test_setup_and_unload(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    entry = setup_entry
    assert entry.state is ConfigEntryState.LOADED
    data = entry.runtime_data
    assert data.client.address == ADDRESS
    assert data.profile.key == "lionchief"
    # Connect on demand: nothing has been connected yet.
    assert connector.clients == []

    device = device_entry(hass, entry)
    assert device.name == NAME
    assert device.manufacturer == "Lionel"
    assert device.model == "LionChief"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_while_locomotive_is_off(
    hass: HomeAssistant,
    enable_bluetooth: None,
    connector: FakeConnector,
    mock_config_entry: MockConfigEntry,
    service_info: BluetoothServiceInfoBleak,
) -> None:
    """The entry loads without the locomotive; entities wait for it to advertise."""
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED
    speed = entity_id(hass, "number", "speed")
    assert hass.states.get(speed).state == STATE_UNAVAILABLE
    # The connection sensor says "not connected" instead of "unavailable".
    assert hass.states.get(entity_id(hass, "binary_sensor", "connected")).state == STATE_OFF

    inject_bluetooth_service_info_bleak(hass, service_info)
    await hass.async_block_till_done()
    assert hass.states.get(speed).state == "0.0"
    # The client now uses the real device object instead of the placeholder.
    assert mock_config_entry.runtime_data.client.name == NAME


async def test_failed_platform_setup_stops_client(
    hass: HomeAssistant,
    enable_bluetooth: None,
    connector: FakeConnector,
    mock_config_entry: MockConfigEntry,
) -> None:
    mock_config_entry.add_to_hass(hass)
    with (
        patch.object(
            hass.config_entries, "async_forward_entry_setups", side_effect=RuntimeError("boom")
        ),
        patch("custom_components.lionchief.LionChiefClient.stop", new_callable=AsyncMock) as stop,
    ):
        assert not await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    stop.assert_awaited_once()


async def test_always_connected_connects_at_setup_and_stores_identity(
    hass: HomeAssistant,
    enable_bluetooth: None,
    connector: FakeConnector,
    service_info: BluetoothServiceInfoBleak,
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ADDRESS,
        title=NAME,
        data={CONF_ADDRESS: ADDRESS, CONF_LOCAL_NAME: NAME},
        options={CONF_ALWAYS_CONNECTED: True},
    )
    entry.add_to_hass(hass)
    inject_bluetooth_service_info_bleak(hass, service_info)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await wait_for(lambda: connector.clients and connector.client.is_connected)
    await entry.runtime_data.client.wait_until_synced()
    await hass.async_block_till_done()

    assert len(connector.clients) == 1
    assert entry.data[CONF_IDENTITY]["model_number"] == "LC-TEST"
    assert entry.data[CONF_IDENTITY]["firmware_revision"] == "1.2.3"

    device = device_entry(hass, entry)
    assert device.model == "LC-TEST"
    assert device.sw_version == "1.2.3"
    assert device.hw_version == "HW1"
    assert device.serial_number == "SN123"
    assert device.manufacturer == "Lionel LLC"

    # Unloading closes the connection politely.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert connector.client.writes[-1] == disconnect_frame()
    assert not connector.client.is_connected


async def test_stop_event_closes_connection(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    await setup_entry.runtime_data.client.set_speed(4)
    assert connector.client.writes == [speed_frame(4)]
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert not connector.client.is_connected
    assert connector.client.writes[-1] == disconnect_frame()


async def test_remove_entry_cleans_up(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    setup_entry.runtime_data.coordinator.async_report_unsupported()
    issue_id = f"{ISSUE_UNSUPPORTED_DEVICE}_{setup_entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None

    with patch("custom_components.lionchief.bluetooth.async_rediscover_address") as rediscover:
        await hass.config_entries.async_remove(setup_entry.entry_id)
        await hass.async_block_till_done()
    rediscover.assert_called_once_with(hass, ADDRESS)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_options_apply_without_reload(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    """Changing a connection option keeps a moving train moving."""
    data = setup_entry.runtime_data
    await data.client.set_speed(5)

    hass.config_entries.async_update_entry(
        setup_entry,
        options={**setup_entry.options, CONF_IDLE_TIMEOUT: 30, CONF_WRITE_MODE: "without_response"},
    )
    await hass.async_block_till_done()

    assert setup_entry.runtime_data is data, "the entry was reloaded"
    assert connector.client.is_connected
    assert len(connector.clients) == 1
    await data.client.set_speed(6)
    assert connector.client.write_responses[-1] is False


async def test_always_connected_option_connects_right_away(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    hass.config_entries.async_update_entry(
        setup_entry, options={**setup_entry.options, CONF_ALWAYS_CONNECTED: True}
    )
    await hass.async_block_till_done()
    assert setup_entry.runtime_data.client.always_connected
    await wait_for(lambda: connector.clients and connector.client.is_connected)


async def test_entity_option_reloads_the_entry(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Options that add or remove entities reload the entry."""
    data = setup_entry.runtime_data
    hass.config_entries.async_update_entry(
        setup_entry,
        options={**setup_entry.options, CONF_LOCOMOTIVE_TYPE: "lionchief_plus_2"},
    )
    await hass.async_block_till_done()
    assert setup_entry.state is ConfigEntryState.LOADED
    assert setup_entry.runtime_data is not data
    assert setup_entry.runtime_data.profile.key == "lionchief_plus_2"
    # The smoke switch only exists for this family.
    entity_id(hass, "switch", "smoke")


async def test_entity_option_reload_waits_until_stopped(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    """A reload closes the connection, which would stop a moving train."""
    data = setup_entry.runtime_data
    await data.client.set_speed(8)
    hass.config_entries.async_update_entry(
        setup_entry, options={**setup_entry.options, CONF_ANNOUNCEMENT_COUNT: 2}
    )
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is data
    assert connector.client.is_connected

    await data.client.set_speed(0)
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is not data
    assert setup_entry.state is ConfigEntryState.LOADED


async def test_options_reach_the_client_while_a_reload_waits(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Settings that need no reload apply at once, even when a reload has to wait."""
    data = setup_entry.runtime_data
    await data.client.set_speed(8)
    hass.config_entries.async_update_entry(
        setup_entry,
        options={**setup_entry.options, CONF_ANNOUNCEMENT_COUNT: 2, CONF_ALWAYS_CONNECTED: True},
    )
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is data
    assert data.client.always_connected


async def enable_resume_and_wait_for_reload(
    hass: HomeAssistant, entry: MockConfigEntry, speed: int
) -> None:
    """Set the train moving with "resume speed" on, then ask for a reload."""
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_RESUME_SPEED: True}
    )
    await hass.async_block_till_done()
    await entry.runtime_data.client.set_speed(speed)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_ANNOUNCEMENT_COUNT: 2}
    )
    await hass.async_block_till_done()


async def test_reload_waits_for_a_speed_to_be_resumed(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    """A dropped link stops the train, but "resume speed" sets it moving again."""
    data = setup_entry.runtime_data
    await enable_resume_and_wait_for_reload(hass, setup_entry, 8)

    connector.client.simulate_disconnect()
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is data, "reloaded while a speed waited to be resumed"
    await wait_for(lambda: data.client.state.speed == 8)
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is data

    await data.client.set_speed(0)
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is not data


async def test_reload_after_a_resume_that_gave_up(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    """Giving up on the resume changes no state; the presence check reloads then."""
    data = setup_entry.runtime_data
    await enable_resume_and_wait_for_reload(hass, setup_entry, 8)

    connector.failures.append(BleakNotFoundError("gone"))
    connector.client.simulate_disconnect()
    await wait_for(lambda: connector.calls == 2 and not data.client.resume_pending)
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is data

    async_fire_time_changed(hass, dt_util.utcnow() + PRESENCE_INTERVAL)
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is not data


async def test_reload_waits_for_a_running_command(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    """A command may set the train moving; the reload waits for it to finish."""
    data = setup_entry.runtime_data
    connector.gate = asyncio.Event()  # connecting hangs for now
    command = hass.async_create_task(
        hass.services.async_call(
            "light",
            "turn_on",
            {ATTR_ENTITY_ID: entity_id(hass, "light", "headlight")},
            blocking=True,
        )
    )
    await wait_for(lambda: connector.calls == 1)
    data.coordinator.async_reload_when_safe()
    # Not async_block_till_done: it would wait for the hanging command.
    await asyncio.sleep(0.01)
    assert setup_entry.runtime_data is data

    connector.gate.set()
    await command
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is not data


async def test_commands_are_refused_once_a_reload_is_scheduled(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        coordinator.async_reload_when_safe()
        coordinator.async_reload_when_safe()
        reload.assert_called_once_with(setup_entry.entry_id)
        with pytest.raises(HomeAssistantError, match="is applying new settings"):
            await hass.services.async_call(
                "number",
                "set_value",
                {ATTR_ENTITY_ID: entity_id(hass, "number", "speed"), "value": 5},
                blocking=True,
            )
    assert connector.calls == 0


async def test_removing_the_entry_drops_a_waiting_reload(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Stopping the client on unload must not schedule a reload of the removed entry."""
    await setup_entry.runtime_data.client.set_speed(5)
    hass.config_entries.async_update_entry(
        setup_entry, options={**setup_entry.options, CONF_ANNOUNCEMENT_COUNT: 2}
    )
    await hass.async_block_till_done()
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        await hass.config_entries.async_remove(setup_entry.entry_id)
        await hass.async_block_till_done()
    reload.assert_not_called()


async def test_shutdown_drops_a_waiting_reload(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    await setup_entry.runtime_data.client.set_speed(5)
    hass.config_entries.async_update_entry(
        setup_entry, options={**setup_entry.options, CONF_ANNOUNCEMENT_COUNT: 2}
    )
    await hass.async_block_till_done()
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        hass.set_state(CoreState.stopping)
        try:
            hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
            await hass.async_block_till_done()
        finally:
            hass.set_state(CoreState.running)
    reload.assert_not_called()
    assert not connector.client.is_connected


async def test_data_only_update_changes_nothing(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    data = setup_entry.runtime_data
    hass.config_entries.async_update_entry(
        setup_entry, data={**setup_entry.data, CONF_IDENTITY: {"model_number": "X"}}
    )
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is data
