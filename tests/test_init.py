"""Tests for setup, unload and lifecycle."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lionchief.const import (
    CONF_ALWAYS_CONNECTED,
    CONF_IDENTITY,
    CONF_LOCAL_NAME,
    DOMAIN,
)
from custom_components.lionchief.lionchief_ble.protocol import disconnect_frame, speed_frame
from tests import ADDRESS, NAME
from tests.bluetooth import inject_bluetooth_service_info_bleak
from tests.fake_ble import FakeConnector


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

    device = dr.async_get(hass).async_get_device(connections={(dr.CONNECTION_BLUETOOTH, ADDRESS)})
    assert device is not None
    assert device.name == NAME
    assert device.manufacturer == "Lionel"
    assert device.model == "LionChief"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_retries_when_locomotive_not_seen(
    hass: HomeAssistant,
    enable_bluetooth: None,
    connector: FakeConnector,
    mock_config_entry: MockConfigEntry,
) -> None:
    mock_config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_always_connected_connects_at_setup_and_stores_identity(
    hass: HomeAssistant, enable_bluetooth: None, connector: FakeConnector, service_info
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

    assert len(connector.clients) == 1
    assert connector.client.is_connected
    assert entry.data[CONF_IDENTITY]["model_number"] == "LC-TEST"
    assert entry.data[CONF_IDENTITY]["firmware_revision"] == "1.2.3"

    device = dr.async_get(hass).async_get_device(connections={(dr.CONNECTION_BLUETOOTH, ADDRESS)})
    assert device is not None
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


async def test_remove_entry_rediscovers_address(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    with patch("custom_components.lionchief.bluetooth.async_rediscover_address") as rediscover:
        await hass.config_entries.async_remove(setup_entry.entry_id)
        await hass.async_block_till_done()
    rediscover.assert_called_once_with(hass, ADDRESS)
