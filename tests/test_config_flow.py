"""Tests for the config and options flows."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.config_entries import SOURCE_BLUETOOTH, SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lionchief.const import (
    CONF_ALWAYS_CONNECTED,
    CONF_ANNOUNCEMENT_COUNT,
    CONF_HORN_PULSE_DURATION,
    CONF_IDLE_TIMEOUT,
    CONF_LOCAL_NAME,
    CONF_LOCOMOTIVE_TYPE,
    CONF_RESUME_SPEED,
    DOMAIN,
)
from tests import ADDRESS, LIONCHIEF_SERVICE_UUIDS, NAME
from tests.bluetooth import inject_bluetooth_service_info_bleak, make_service_info

OTHER_ADDRESS = "11:22:33:44:55:66"


async def test_bluetooth_discovery(
    hass: HomeAssistant, enable_bluetooth: None, service_info
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=service_info
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"
    assert result["description_placeholders"] == {"name": NAME, "address": ADDRESS}

    with patch("custom_components.lionchief.async_setup_entry", return_value=True) as setup:
        result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input={})
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == NAME
    assert result["data"] == {CONF_ADDRESS: ADDRESS, CONF_LOCAL_NAME: NAME}
    assert result["result"].unique_id == ADDRESS
    assert setup.call_count == 1


async def test_bluetooth_discovery_already_configured(
    hass: HomeAssistant, enable_bluetooth: None, service_info, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=service_info
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_bluetooth_discovery_not_supported(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    info = make_service_info(OTHER_ADDRESS, "Lamp", ["0000ffe0-0000-1000-8000-00805f9b34fb"])
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=info
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


async def test_bluetooth_discovery_by_name_only(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    """An advertisement without service UUIDs is accepted on the LC- name prefix."""
    info = make_service_info(OTHER_ADDRESS, "LC-0-2-1234-ABCD", [])
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=info
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"


async def test_bluetooth_discovery_without_name(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    info = make_service_info(OTHER_ADDRESS, None, LIONCHIEF_SERVICE_UUIDS)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=info
    )
    assert result["type"] is FlowResultType.FORM
    with patch("custom_components.lionchief.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input={})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "LionChief 5566"


async def test_user_flow(hass: HomeAssistant, enable_bluetooth: None, service_info) -> None:
    inject_bluetooth_service_info_bleak(hass, service_info)
    # A foreign device must not be offered.
    inject_bluetooth_service_info_bleak(
        hass, make_service_info(OTHER_ADDRESS, "Lamp", ["0000ffe0-0000-1000-8000-00805f9b34fb"])
    )
    await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    options = result["data_schema"].schema[CONF_ADDRESS].container
    assert list(options) == [ADDRESS]
    assert options[ADDRESS] == f"{NAME} ({ADDRESS})"

    with patch("custom_components.lionchief.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input={CONF_ADDRESS: ADDRESS}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == NAME
    assert result["data"] == {CONF_ADDRESS: ADDRESS, CONF_LOCAL_NAME: NAME}


async def test_user_flow_no_devices(hass: HomeAssistant, enable_bluetooth: None) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_user_flow_skips_configured(
    hass: HomeAssistant, enable_bluetooth: None, service_info, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    inject_bluetooth_service_info_bleak(hass, service_info)
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_options_flow(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    entry = setup_entry
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_IDLE_TIMEOUT: 30,
            CONF_ALWAYS_CONNECTED: True,
            CONF_HORN_PULSE_DURATION: 2.5,
            CONF_LOCOMOTIVE_TYPE: "lionchief_plus_2",
            CONF_ANNOUNCEMENT_COUNT: 3,
            CONF_RESUME_SPEED: True,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        CONF_IDLE_TIMEOUT: 30,
        CONF_ALWAYS_CONNECTED: True,
        CONF_HORN_PULSE_DURATION: 2.5,
        CONF_LOCOMOTIVE_TYPE: "lionchief_plus_2",
        CONF_ANNOUNCEMENT_COUNT: 3,
        CONF_RESUME_SPEED: True,
    }
    # The entry is reloaded with the new options applied.
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.profile.key == "lionchief_plus_2"
    assert entry.runtime_data.client.always_connected
