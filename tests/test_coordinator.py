"""Tests for the coordinator's event and identity handling."""

from __future__ import annotations

from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.lionchief.const import CONF_IDENTITY, CONF_LOCAL_NAME, DOMAIN, EVENT_FRAME
from custom_components.lionchief.lionchief_ble.models import DeviceIdentity
from tests import ADDRESS, NAME
from tests.bluetooth import inject_bluetooth_service_info_bleak
from tests.fake_ble import FakeConnector


async def test_frame_events(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    events = async_capture_events(hass, EVENT_FRAME)
    await setup_entry.runtime_data.client.connect()
    connector.client.simulate_notification(bytes.fromhex("0081020501030C0F"))
    connector.client.simulate_notification(bytes.fromhex("00A3000000"))
    await hass.async_block_till_done()

    assert len(events) == 2
    first = events[0].data
    assert first["address"] == ADDRESS
    assert first["frame"] == "00 81 02 05 01 03 0C 0F"
    assert first["opcode"] == 0x81
    assert first["parsed"] == {"speed": 5, "direction": "forward", "lights": True, "bell": True}
    assert first["device_id"] is not None
    second = events[1].data
    assert second["opcode"] == 0xA3
    assert second["parsed"] is None


async def test_identity_updates_device_and_entry(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    coordinator._handle_identity(DeviceIdentity(model_number="Thomas", firmware_revision="2.0"))
    await hass.async_block_till_done()

    assert setup_entry.data[CONF_IDENTITY]["model_number"] == "Thomas"
    device = dr.async_get(hass).async_get_device(connections={(dr.CONNECTION_BLUETOOTH, ADDRESS)})
    assert device is not None
    assert device.model == "Thomas"
    assert device.sw_version == "2.0"
    assert device.manufacturer == "Lionel"  # unchanged when the locomotive does not report one

    # An empty identity is stored but does not blank the device page.
    coordinator._handle_identity(DeviceIdentity())
    await hass.async_block_till_done()
    device = dr.async_get(hass).async_get_device(connections={(dr.CONNECTION_BLUETOOTH, ADDRESS)})
    assert device is not None
    assert device.model == "Thomas"


async def test_setup_uses_stored_identity(
    hass: HomeAssistant, enable_bluetooth: None, connector: FakeConnector, service_info
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ADDRESS,
        title=NAME,
        data={
            CONF_ADDRESS: ADDRESS,
            CONF_LOCAL_NAME: NAME,
            CONF_IDENTITY: {"model_number": "Stored LC+", "firmware_revision": "9"},
        },
    )
    entry.add_to_hass(hass)
    inject_bluetooth_service_info_bleak(hass, service_info)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.runtime_data.profile.key == "lionchief_plus_2"
    device = dr.async_get(hass).async_get_device(connections={(dr.CONNECTION_BLUETOOTH, ADDRESS)})
    assert device is not None
    assert device.model == "Stored LC+"
    assert device.sw_version == "9"
    # Smoke is offered for this family (disabled by default).
    assert er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{ADDRESS}_smoke") is not None
