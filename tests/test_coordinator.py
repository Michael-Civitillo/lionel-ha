"""Tests for the coordinator: events, identity, availability and repair issues."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

from bleak_retry_connector import BleakNotFoundError
from homeassistant.components.bluetooth import (
    MONOTONIC_TIME,
    BluetoothChange,
    BluetoothServiceInfoBleak,
)
from homeassistant.const import CONF_ADDRESS, STATE_OFF, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest

from custom_components.lionchief import coordinator as coordinator_module
from custom_components.lionchief.const import (
    CONF_ALWAYS_CONNECTED,
    CONF_IDENTITY,
    CONF_LOCAL_NAME,
    DOMAIN,
    EVENT_FRAME,
    ISSUE_NO_CONNECTABLE_ADAPTER,
    ISSUE_UNSUPPORTED_DEVICE,
)
from custom_components.lionchief.coordinator import (
    LISTEN_ONLY_GRACE,
    PRESENCE_INTERVAL,
    RELEASE_GRACE,
)
from custom_components.lionchief.lionchief_ble.const import CHAR_MODEL_NUMBER_UUID
from custom_components.lionchief.lionchief_ble.models import DeviceIdentity
from tests import ADDRESS, LIONCHIEF_SERVICE_UUIDS, NAME
from tests.bluetooth import inject_bluetooth_service_info_bleak, make_service_info
from tests.common import MockConfigEntry, async_capture_events, async_fire_time_changed
from tests.conftest import TEST_OPTIONS
from tests.fake_ble import FakeConnector
from tests.helpers import device_entry, entity_id, wait_for

LISTEN_ONLY_SOURCE = "AA:BB:CC:00:00:01"


def advance_clock(seconds: float):  # type: ignore[no-untyped-def]
    """Move the coordinator's Bluetooth clock forward (returns a patch)."""
    target = MONOTONIC_TIME() + seconds
    return patch.object(coordinator_module, "MONOTONIC_TIME", return_value=target)


def issue(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> ir.IssueEntry | None:
    """Return the repair issue of this locomotive, if it exists."""
    return ir.async_get(hass).async_get_issue(DOMAIN, f"{key}_{entry.entry_id}")


# ----------------------------------------------------------------------
# Frame events and identity
# ----------------------------------------------------------------------
async def test_frame_events(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    events = async_capture_events(hass, EVENT_FRAME)
    await setup_entry.runtime_data.client.connect()
    status = bytes.fromhex("0081020501030C0F")
    connector.client.simulate_notification(status)
    # Some locomotives repeat a frame; the copy is not reported again.
    connector.client.simulate_notification(status)
    connector.client.simulate_notification(bytes.fromhex("00A3000000"))
    await hass.async_block_till_done()

    assert len(events) == 2
    first = events[0].data
    assert first["address"] == ADDRESS
    assert first["frame"] == "00 81 02 05 01 03 0C 0F"
    assert first["opcode"] == 0x81
    assert first["parsed"] == {"speed": 5, "direction": "forward", "lights": True, "bell": True}
    assert first["device_id"] == device_entry(hass, setup_entry).id
    second = events[1].data
    assert second["opcode"] == 0xA3
    assert second["parsed"] is None

    # A repeat after the quiet period is reported.
    with patch.object(coordinator_module, "FRAME_EVENT_INTERVAL", 0):
        connector.client.simulate_notification(bytes.fromhex("00A3000000"))
        await hass.async_block_till_done()
    assert len(events) == 3


async def test_identity_updates_device_and_entry(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    coordinator._handle_identity(DeviceIdentity(model_number="Thomas", firmware_revision="2.0"))
    await hass.async_block_till_done()

    assert setup_entry.data[CONF_IDENTITY]["model_number"] == "Thomas"
    device = device_entry(hass, setup_entry)
    assert device.model == "Thomas"
    assert device.sw_version == "2.0"
    assert device.manufacturer == "Lionel"  # unchanged when the locomotive does not report one
    # Same family: no reload.
    assert setup_entry.runtime_data.coordinator is coordinator

    # An empty identity is stored but does not blank the device page.
    coordinator._handle_identity(DeviceIdentity())
    await hass.async_block_till_done()
    assert device_entry(hass, setup_entry).model == "Thomas"


async def test_identity_of_another_family_reloads_once_stopped(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    """Device Information that reveals another family brings its entities, safely."""
    connector.client_kwargs["identity"] = {CHAR_MODEL_NUMBER_UUID: b"LC+ 2.0 Hudson"}
    data = setup_entry.runtime_data
    await data.client.set_speed(6)
    await data.client.wait_until_synced()
    await hass.async_block_till_done()
    assert setup_entry.data[CONF_IDENTITY]["model_number"] == "LC+ 2.0 Hudson"
    assert setup_entry.runtime_data is data, "reloaded while the train was moving"

    await data.client.stop_train()
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is not data
    assert setup_entry.runtime_data.profile.key == "lionchief_plus_2"
    assert er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{ADDRESS}_smoke")


async def test_setup_uses_stored_identity(
    hass: HomeAssistant,
    enable_bluetooth: None,
    connector: FakeConnector,
    service_info: BluetoothServiceInfoBleak,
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
        options=dict(TEST_OPTIONS),
    )
    entry.add_to_hass(hass)
    inject_bluetooth_service_info_bleak(hass, service_info)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.runtime_data.profile.key == "lionchief_plus_2"
    device = device_entry(hass, entry)
    assert device.model == "Stored LC+"
    assert device.sw_version == "9"
    # Smoke is offered for this family (disabled by default).
    assert er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{ADDRESS}_smoke")


# ----------------------------------------------------------------------
# Availability
# ----------------------------------------------------------------------
async def test_availability_follows_bluetooth(
    hass: HomeAssistant, setup_entry: MockConfigEntry, service_info: BluetoothServiceInfoBleak
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    speed = entity_id(hass, "number", "speed")
    connected = entity_id(hass, "binary_sensor", "connected")
    assert hass.states.get(speed).state == "0.0"

    coordinator._handle_unavailable(service_info)
    await hass.async_block_till_done()
    assert hass.states.get(speed).state == STATE_UNAVAILABLE
    assert hass.states.get(connected).state == STATE_OFF  # stays available

    # Once Home Assistant has forgotten a device, its next advertisement is
    # always reported.
    coordinator._handle_advertisement(
        make_service_info(ADDRESS, NAME, LIONCHIEF_SERVICE_UUIDS), BluetoothChange.ADVERTISEMENT
    )
    await hass.async_block_till_done()
    assert hass.states.get(speed).state == "0.0"


async def test_connection_keeps_entities_available(
    hass: HomeAssistant, setup_entry: MockConfigEntry, service_info: BluetoothServiceInfoBleak
) -> None:
    """A connected locomotive stops advertising; that must not make it unavailable."""
    coordinator = setup_entry.runtime_data.coordinator
    await coordinator.client.connect()
    coordinator._handle_unavailable(service_info)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id(hass, "number", "speed")).state == "0.0"


async def test_released_locomotive_must_be_heard_again(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """After a connection ends, a locomotive that stays silent (power cut) goes unavailable."""
    coordinator = setup_entry.runtime_data.coordinator
    speed = entity_id(hass, "number", "speed")
    await coordinator.client.connect()
    await coordinator.client.disconnect()
    await hass.async_block_till_done()

    coordinator._async_check_presence()
    await hass.async_block_till_done()
    assert hass.states.get(speed).state == "0.0", "unavailable before the grace period ended"

    with advance_clock(RELEASE_GRACE + 1):
        coordinator._async_check_presence()
    await hass.async_block_till_done()
    assert hass.states.get(speed).state == STATE_UNAVAILABLE


async def test_presence_check_notices_a_repeated_advertisement(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Home Assistant does not report an unchanged advertisement; the presence check does."""
    coordinator = setup_entry.runtime_data.coordinator
    speed = entity_id(hass, "number", "speed")
    await coordinator.client.connect()
    await coordinator.client.disconnect()
    with advance_clock(RELEASE_GRACE + 1):
        coordinator._async_check_presence()
    await hass.async_block_till_done()
    assert hass.states.get(speed).state == STATE_UNAVAILABLE

    # The locomotive is back with exactly the same advertisement as before.
    inject_bluetooth_service_info_bleak(
        hass,
        make_service_info(
            ADDRESS, NAME, LIONCHIEF_SERVICE_UUIDS, time=MONOTONIC_TIME() + RELEASE_GRACE + 2
        ),
    )
    await hass.async_block_till_done()
    assert hass.states.get(speed).state == STATE_UNAVAILABLE, "expected no callback"

    # The periodic check reads when it was last heard.
    async_fire_time_changed(hass, dt_util.utcnow() + PRESENCE_INTERVAL)
    await hass.async_block_till_done()
    assert hass.states.get(speed).state == "0.0"


async def test_only_a_returning_locomotive_lifts_the_connect_pause(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Otherwise a device that keeps refusing connections is retried on every advertisement."""
    coordinator = setup_entry.runtime_data.coordinator
    info = make_service_info(ADDRESS, NAME, LIONCHIEF_SERVICE_UUIDS)
    await coordinator.client.connect()
    await coordinator.client.disconnect()

    with patch.object(coordinator.client, "async_request_connect") as request:
        # The first advertisement after a connection ended: try right away.
        coordinator._handle_advertisement(info, BluetoothChange.ADVERTISEMENT)
        assert request.call_args.kwargs == {"reset_backoff": True}
        # Seen all along: keep the client's pause after failed attempts.
        coordinator._handle_advertisement(info, BluetoothChange.ADVERTISEMENT)
        assert request.call_args.kwargs == {"reset_backoff": False}
        # Back after Home Assistant lost it: try right away.
        coordinator._handle_unavailable(info)
        coordinator._handle_advertisement(info, BluetoothChange.ADVERTISEMENT)
        assert request.call_args.kwargs == {"reset_backoff": True}


async def test_always_connected_watchdog(
    hass: HomeAssistant,
    enable_bluetooth: None,
    connector: FakeConnector,
    service_info: BluetoothServiceInfoBleak,
) -> None:
    """The presence check keeps trying to connect while the locomotive is seen."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ADDRESS,
        title=NAME,
        data={CONF_ADDRESS: ADDRESS, CONF_LOCAL_NAME: NAME},
        options={**TEST_OPTIONS, CONF_ALWAYS_CONNECTED: True},
    )
    entry.add_to_hass(hass)
    inject_bluetooth_service_info_bleak(hass, service_info)
    # The remote holds the locomotive at first: connecting fails.
    connector.fail_next = BleakNotFoundError("busy")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await wait_for(lambda: connector.calls == 1)
    assert connector.clients == []

    # Nothing new is advertised; the periodic check retries once the
    # client's back-off allows it.
    coordinator = entry.runtime_data.coordinator
    async with asyncio.timeout(2):
        while not connector.clients:
            coordinator._async_presence_tick(dt_util.utcnow())
            await asyncio.sleep(0.01)
    await wait_for(lambda: connector.client.is_connected)


# ----------------------------------------------------------------------
# Repair issues
# ----------------------------------------------------------------------
async def test_listen_only_adapter_issue(
    hass: HomeAssistant,
    enable_bluetooth: None,
    connector: FakeConnector,
    mock_config_entry: MockConfigEntry,
) -> None:
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = mock_config_entry.runtime_data.coordinator

    # Only an adapter that cannot connect hears the locomotive.
    inject_bluetooth_service_info_bleak(
        hass,
        make_service_info(
            ADDRESS, NAME, LIONCHIEF_SERVICE_UUIDS, connectable=False, source=LISTEN_ONLY_SOURCE
        ),
    )
    await hass.async_block_till_done()
    assert issue(hass, mock_config_entry, ISSUE_NO_CONNECTABLE_ADAPTER) is None, "raised too early"
    assert hass.states.get(entity_id(hass, "number", "speed")).state == STATE_UNAVAILABLE

    with advance_clock(LISTEN_ONLY_GRACE + 1):
        coordinator._async_presence_tick(dt_util.utcnow())
    found = issue(hass, mock_config_entry, ISSUE_NO_CONNECTABLE_ADAPTER)
    assert found is not None
    assert found.translation_placeholders == {"name": NAME, "adapter": LISTEN_ONLY_SOURCE}

    # An adapter that can connect hears it now: the issue goes away.
    inject_bluetooth_service_info_bleak(
        hass, make_service_info(ADDRESS, NAME, LIONCHIEF_SERVICE_UUIDS, rssi=-40)
    )
    await hass.async_block_till_done()
    coordinator._async_presence_tick(dt_util.utcnow())
    await hass.async_block_till_done()
    assert issue(hass, mock_config_entry, ISSUE_NO_CONNECTABLE_ADAPTER) is None
    assert hass.states.get(entity_id(hass, "number", "speed")).state == "0.0"


async def test_unsupported_device_issue(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    connector.client_kwargs["has_command_char"] = False
    with pytest.raises(HomeAssistantError, match="does not accept LionChief commands"):
        await hass.services.async_call(
            "button", "press", {"entity_id": entity_id(hass, "button", "stop")}, blocking=True
        )
    found = issue(hass, setup_entry, ISSUE_UNSUPPORTED_DEVICE)
    assert found is not None
    assert found.translation_placeholders == {"name": NAME}

    # A later successful connection clears it.
    connector.client_kwargs["has_command_char"] = True
    await hass.services.async_call(
        "button", "press", {"entity_id": entity_id(hass, "button", "stop")}, blocking=True
    )
    await hass.async_block_till_done()
    assert issue(hass, setup_entry, ISSUE_UNSUPPORTED_DEVICE) is None
