"""Tests for the config and options flows."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import SOURCE_BLUETOOTH, SOURCE_USER
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.lionchief.config_flow import normalize_address, short_name
from custom_components.lionchief.const import (
    CONF_ALWAYS_CONNECTED,
    CONF_ANNOUNCEMENT_COUNT,
    CONF_CHECKSUM_MODE,
    CONF_HORN_PULSE_DURATION,
    CONF_IDLE_TIMEOUT,
    CONF_LOCAL_NAME,
    CONF_LOCOMOTIVE_TYPE,
    CONF_NOT_LISTED,
    CONF_RESUME_SPEED,
    CONF_SEND_DISCONNECT_NOTICE,
    CONF_SYNC_STATE,
    CONF_WRITE_MODE,
    DOMAIN,
    HARDWARE_GUIDE_URL,
    SECTION_ADVANCED,
)
from custom_components.lionchief.lionchief_ble.models import WriteMode
from tests import ADDRESS, LIONCHIEF_SERVICE_UUIDS, NAME
from tests.bluetooth import inject_bluetooth_service_info_bleak, make_service_info
from tests.common import MockConfigEntry
from tests.fake_ble import FakeConnector

OTHER_ADDRESS = "11:22:33:44:55:66"
FOREIGN_UUIDS = ["0000ffe0-0000-1000-8000-00805f9b34fb"]
SETUP_ENTRY = "custom_components.lionchief.async_setup_entry"


def choices(result: dict[str, Any]) -> dict[str, str]:
    """Return the options of the address dropdown of a form."""
    return dict(result["data_schema"].schema[CONF_ADDRESS].container)


def default_of(result: dict[str, Any], field: str) -> Any:
    """Return the preselected value of a form field."""
    key = next(key for key in result["data_schema"].schema if key == field)
    return key.default()


async def start_user_flow(hass: HomeAssistant) -> dict[str, Any]:
    """Start the flow the way "Add integration" does."""
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})


async def choose(hass: HomeAssistant, result: dict[str, Any], step: str) -> dict[str, Any]:
    """Pick a menu option."""
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": step})


async def submit(hass: HomeAssistant, result: dict[str, Any], data: dict[str, Any]) -> Any:
    """Submit a form without setting the entry up."""
    with patch(SETUP_ENTRY, return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
        await hass.async_block_till_done()
    return result


# ----------------------------------------------------------------------
# Discovery
# ----------------------------------------------------------------------
async def test_bluetooth_discovery(
    hass: HomeAssistant, enable_bluetooth: None, service_info: BluetoothServiceInfoBleak
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=service_info
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"
    assert result["description_placeholders"] == {"name": NAME, "address": ADDRESS}

    result = await submit(hass, result, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == NAME
    assert result["data"] == {CONF_ADDRESS: ADDRESS, CONF_LOCAL_NAME: NAME}
    assert result["result"].unique_id == ADDRESS


async def test_bluetooth_discovery_already_configured(
    hass: HomeAssistant,
    enable_bluetooth: None,
    service_info: BluetoothServiceInfoBleak,
    mock_config_entry: MockConfigEntry,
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
    info = make_service_info(OTHER_ADDRESS, "Lamp", FOREIGN_UUIDS)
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
    result = await submit(hass, result, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "LionChief 5566"
    assert result["data"] == {CONF_ADDRESS: OTHER_ADDRESS, CONF_LOCAL_NAME: None}


# ----------------------------------------------------------------------
# "Add integration"
# ----------------------------------------------------------------------
async def test_user_flow(
    hass: HomeAssistant, enable_bluetooth: None, service_info: BluetoothServiceInfoBleak
) -> None:
    inject_bluetooth_service_info_bleak(hass, service_info)
    # A foreign device must not be offered.
    inject_bluetooth_service_info_bleak(
        hass, make_service_info(OTHER_ADDRESS, "Lamp", FOREIGN_UUIDS)
    )
    await hass.async_block_till_done()

    result = await start_user_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert choices(result) == {ADDRESS: f"{NAME} ({ADDRESS})"}
    assert default_of(result, CONF_ADDRESS) == ADDRESS

    result = await submit(hass, result, {CONF_ADDRESS: ADDRESS})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == NAME
    assert result["data"] == {CONF_ADDRESS: ADDRESS, CONF_LOCAL_NAME: NAME}


async def test_user_flow_lists_strongest_first(hass: HomeAssistant, enable_bluetooth: None) -> None:
    inject_bluetooth_service_info_bleak(
        hass, make_service_info(ADDRESS, NAME, LIONCHIEF_SERVICE_UUIDS, rssi=-85)
    )
    inject_bluetooth_service_info_bleak(
        hass,
        make_service_info(OTHER_ADDRESS, "LC-0-1-0429-5566", LIONCHIEF_SERVICE_UUIDS, rssi=-45),
    )
    await hass.async_block_till_done()
    result = await start_user_flow(hass)
    assert list(choices(result)) == [OTHER_ADDRESS, ADDRESS]
    assert default_of(result, CONF_ADDRESS) == OTHER_ADDRESS


async def test_user_flow_not_listed(
    hass: HomeAssistant, enable_bluetooth: None, service_info: BluetoothServiceInfoBleak
) -> None:
    inject_bluetooth_service_info_bleak(hass, service_info)
    await hass.async_block_till_done()
    result = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS, CONF_NOT_LISTED: True}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "not_listed"


async def test_user_flow_nothing_found(hass: HomeAssistant, enable_bluetooth: None) -> None:
    result = await start_user_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "not_listed"
    assert list(result["menu_options"]) == ["user", "pick_device", "manual"]
    assert result["description_placeholders"] == {"url": HARDWARE_GUIDE_URL}

    # "Search again" finds the locomotive once it advertises.
    inject_bluetooth_service_info_bleak(
        hass, make_service_info(ADDRESS, NAME, LIONCHIEF_SERVICE_UUIDS)
    )
    await hass.async_block_till_done()
    result = await choose(hass, result, "user")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"


async def test_user_flow_skips_configured(
    hass: HomeAssistant,
    enable_bluetooth: None,
    service_info: BluetoothServiceInfoBleak,
    mock_config_entry: MockConfigEntry,
) -> None:
    mock_config_entry.add_to_hass(hass)
    inject_bluetooth_service_info_bleak(hass, service_info)
    await hass.async_block_till_done()
    result = await start_user_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "not_listed"


async def test_user_flow_without_an_adapter_that_can_connect(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    with patch(
        "custom_components.lionchief.config_flow.bluetooth.async_scanner_count", return_value=0
    ):
        result = await start_user_flow(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_connectable_adapter"
    assert result["description_placeholders"] == {"url": HARDWARE_GUIDE_URL}


async def test_locomotive_heard_only_by_a_listen_only_adapter(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    inject_bluetooth_service_info_bleak(
        hass,
        make_service_info(
            ADDRESS, NAME, LIONCHIEF_SERVICE_UUIDS, connectable=False, source="AA:BB:CC:00:00:01"
        ),
    )
    await hass.async_block_till_done()
    result = await start_user_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "listen_only"
    assert list(result["menu_options"]) == ["user", "manual"]
    assert result["description_placeholders"] == {
        "name": NAME,
        "adapter": "AA:BB:CC:00:00:01",
        "url": HARDWARE_GUIDE_URL,
    }

    # "Add it anyway" offers the address it heard.
    result = await choose(hass, result, "manual")
    assert result["step_id"] == "manual"
    suggested = next(key for key in result["data_schema"].schema if key == CONF_ADDRESS)
    assert suggested.description == {"suggested_value": ADDRESS}
    result = await submit(hass, result, {CONF_ADDRESS: ADDRESS})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == NAME
    assert result["data"] == {CONF_ADDRESS: ADDRESS, CONF_LOCAL_NAME: NAME}


async def test_pick_any_device(hass: HomeAssistant, enable_bluetooth: None) -> None:
    """A locomotive that advertises differently can be picked from all devices."""
    inject_bluetooth_service_info_bleak(
        hass, make_service_info(OTHER_ADDRESS, "Train 7", FOREIGN_UUIDS, rssi=-50)
    )
    await hass.async_block_till_done()
    result = await choose(hass, await start_user_flow(hass), "pick_device")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "pick_device"
    assert choices(result) == {OTHER_ADDRESS: f"Train 7 ({OTHER_ADDRESS}, -50 dBm)"}

    result = await submit(hass, result, {CONF_ADDRESS: OTHER_ADDRESS})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Train 7"
    assert result["data"] == {CONF_ADDRESS: OTHER_ADDRESS, CONF_LOCAL_NAME: "Train 7"}


async def test_pick_device_with_nothing_in_range(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    result = await choose(hass, await start_user_flow(hass), "pick_device")
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_manual_entry(hass: HomeAssistant, enable_bluetooth: None) -> None:
    result = await choose(hass, await start_user_flow(hass), "manual")
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: "not an address"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_ADDRESS: "invalid_address"}

    result = await submit(
        hass, result, {CONF_ADDRESS: " aa-bb-cc-dd-ee-ff ", CONF_NAME: "Polar Express"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Polar Express"
    assert result["data"] == {CONF_ADDRESS: ADDRESS, CONF_LOCAL_NAME: None}
    assert result["result"].unique_id == ADDRESS


async def test_manual_entry_without_name(hass: HomeAssistant, enable_bluetooth: None) -> None:
    result = await choose(hass, await start_user_flow(hass), "manual")
    result = await submit(hass, result, {CONF_ADDRESS: "aabbccddeeff"})
    assert result["title"] == "LionChief EEFF"


async def test_manual_entry_already_configured(
    hass: HomeAssistant, enable_bluetooth: None, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    result = await choose(hass, await start_user_flow(hass), "manual")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS.lower()}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("aa:bb:cc:dd:ee:ff", ADDRESS),
        ("AA-BB-CC-DD-EE-FF", ADDRESS),
        ("aabb.ccdd.eeff", ADDRESS),
        (" aabbccddeeff\n", ADDRESS),
        (
            "12345678-9abc-def0-1234-56789abcdef0",
            "12345678-9ABC-DEF0-1234-56789ABCDEF0",
        ),
        ("aa:bb:cc:dd:ee", None),
        ("gg:bb:cc:dd:ee:ff", None),
        ("", None),
    ],
)
def test_normalize_address(text: str, expected: str | None) -> None:
    assert normalize_address(text) == expected


def test_short_name() -> None:
    assert short_name("44:a6:e5:12:75:4d") == "LionChief 754D"


# ----------------------------------------------------------------------
# Options
# ----------------------------------------------------------------------
async def test_options_flow(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    entry = setup_entry
    data = entry.runtime_data
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_IDLE_TIMEOUT: 30.0,
            CONF_ALWAYS_CONNECTED: False,
            CONF_HORN_PULSE_DURATION: 2.5,
            CONF_LOCOMOTIVE_TYPE: "auto",
            CONF_ANNOUNCEMENT_COUNT: 6.0,
            CONF_RESUME_SPEED: True,
            SECTION_ADVANCED: {
                CONF_SYNC_STATE: False,
                CONF_SEND_DISCONNECT_NOTICE: False,
                CONF_WRITE_MODE: "with_response",
                CONF_CHECKSUM_MODE: "standard",
            },
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # Stored flat, with whole numbers where the form returns floats.
    assert entry.options == {
        CONF_IDLE_TIMEOUT: 30,
        CONF_ALWAYS_CONNECTED: False,
        CONF_HORN_PULSE_DURATION: 2.5,
        CONF_LOCOMOTIVE_TYPE: "auto",
        CONF_ANNOUNCEMENT_COUNT: 6,
        CONF_RESUME_SPEED: True,
        CONF_SYNC_STATE: False,
        CONF_SEND_DISCONNECT_NOTICE: False,
        CONF_WRITE_MODE: "with_response",
        CONF_CHECKSUM_MODE: "standard",
    }
    # Applied to the running client, without a reload.
    assert entry.runtime_data is data
    await data.client.set_speed(3)
    assert connector.client.write_responses[-1] is WriteMode.WITH_RESPONSE.response


async def test_options_form_shows_stored_values(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    hass.config_entries.async_update_entry(
        setup_entry, options={**setup_entry.options, CONF_WRITE_MODE: "without_response"}
    )
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    schema = result["data_schema"].schema
    assert default_of(result, CONF_IDLE_TIMEOUT) == 0
    assert default_of(result, CONF_ANNOUNCEMENT_COUNT) == 6
    advanced = schema[SECTION_ADVANCED]
    assert advanced.options == {"collapsed": True}
    stored = {str(key): key.default() for key in advanced.schema.schema}
    assert stored[CONF_WRITE_MODE] == "without_response"
    assert stored[CONF_SYNC_STATE] is False  # the test entry switches it off
