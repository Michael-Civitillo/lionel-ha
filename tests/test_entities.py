"""Tests for the entity platforms."""

from __future__ import annotations

from homeassistant.components.bluetooth import BluetoothChange
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lionchief.const import DOMAIN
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
from tests import ADDRESS, NAME
from tests.fake_ble import FakeConnector


def eid(hass: HomeAssistant, platform: str, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{ADDRESS}_{key}")
    assert entity_id is not None, f"{platform} {key} not registered"
    return entity_id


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
    ("switch", "bell", None, True),
    ("switch", "horn", None, True),
    ("light", "headlight", None, True),
    ("button", "stop", None, True),
    ("button", "horn_blast", None, True),
    ("button", "announce_random", None, True),
    ("button", "disconnect", EntityCategory.CONFIG, True),
    *((("button", f"announcement_{i}", None, False)) for i in range(1, 7)),
    ("binary_sensor", "connected", EntityCategory.DIAGNOSTIC, True),
    ("sensor", "rssi", EntityCategory.DIAGNOSTIC, False),
    ("sensor", "last_frame", EntityCategory.DIAGNOSTIC, False),
}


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
    assert (
        hass.states.get(eid(hass, "number", "speed")).attributes["friendly_name"] == f"{NAME} Speed"
    )
    assert (
        hass.states.get(eid(hass, "light", "headlight")).attributes["friendly_name"]
        == f"{NAME} Headlight"
    )
    assert (
        hass.states.get(eid(hass, "button", "announce_random")).attributes["friendly_name"]
        == f"{NAME} Random announcement"
    )


async def test_speed_and_direction(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    speed = eid(hass, "number", "speed")
    direction = eid(hass, "select", "direction")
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

    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: eid(hass, "button", "stop")}, blocking=True
    )
    assert connector.client.writes[-1] == speed_frame(0)
    assert hass.states.get(speed).state == "0.0"


async def test_sounds_lights_and_volumes(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    bell = eid(hass, "switch", "bell")
    horn = eid(hass, "switch", "horn")
    light = eid(hass, "light", "headlight")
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
    await hass.services.async_call(
        "number",
        "set_value",
        {ATTR_ENTITY_ID: eid(hass, "number", "master_volume"), "value": 5},
        blocking=True,
    )
    await hass.services.async_call(
        "number",
        "set_value",
        {ATTR_ENTITY_ID: eid(hass, "number", "horn_volume"), "value": 9},
        blocking=True,
    )
    assert connector.client.writes == [
        master_volume_frame(5),
        sound_volume_frame(SoundChannel.HORN, 9),
    ]
    assert hass.states.get(eid(hass, "number", "horn_volume")).attributes["max"] == 15
    assert hass.states.get(eid(hass, "number", "master_volume")).attributes["max"] == 7


async def test_buttons(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: eid(hass, "button", "horn_blast")}, blocking=True
    )
    assert connector.client.writes == [horn_frame(True), horn_frame(False)]
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: eid(hass, "button", "announce_random")}, blocking=True
    )
    assert connector.client.writes[-1] == announce_frame(0)

    connected = eid(hass, "binary_sensor", "connected")
    assert hass.states.get(connected).state == STATE_ON
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: eid(hass, "button", "disconnect")}, blocking=True
    )
    assert connector.client.writes[-1] == disconnect_frame()
    assert hass.states.get(connected).state == STATE_OFF


async def test_pitch_select_and_disabled_entities(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    registry = er.async_get(hass)
    for platform, key in (("select", "horn_pitch"), ("sensor", "last_frame"), ("sensor", "rssi")):
        registry.async_update_entity(eid(hass, platform, key), disabled_by=None)
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()

    pitch = eid(hass, "select", "horn_pitch")
    assert hass.states.get(pitch).state == STATE_UNKNOWN
    await hass.services.async_call(
        "select", "select_option", {ATTR_ENTITY_ID: pitch, "option": "highest"}, blocking=True
    )
    assert connector.client.writes[-1] == sound_pitch_frame(SoundChannel.HORN, 2)
    assert hass.states.get(pitch).state == "highest"

    assert hass.states.get(eid(hass, "sensor", "rssi")).state == "-60"

    last_frame = eid(hass, "sensor", "last_frame")
    assert hass.states.get(last_frame).state == STATE_UNKNOWN
    connector.client.simulate_notification(bytes.fromhex("0081020C02030C0D"))
    await hass.async_block_till_done()
    state = hass.states.get(last_frame)
    assert state.state == "00 81 02 0C 02 03 0C 0D"
    assert state.attributes["decoded"]["speed"] == 12
    # The reported speed is shown above but never taken over (see docs/protocol.md).
    assert hass.states.get(eid(hass, "number", "speed")).state == "0.0"
    assert hass.states.get(eid(hass, "select", "direction")).state == "reverse"
    assert hass.states.get(eid(hass, "select", "direction")).state == "reverse"
    assert hass.states.get(eid(hass, "light", "headlight")).state == STATE_ON
    assert hass.states.get(eid(hass, "switch", "bell")).state == STATE_OFF


async def test_command_failure_raises(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    connector.client_kwargs["fail_writes"] = True
    with pytest.raises(HomeAssistantError, match="Could not send the command"):
        await hass.services.async_call(
            "number",
            "set_value",
            {ATTR_ENTITY_ID: eid(hass, "number", "speed"), "value": 3},
            blocking=True,
        )
    assert hass.states.get(eid(hass, "number", "speed")).state == "0.0"


async def test_availability_follows_bluetooth(
    hass: HomeAssistant, setup_entry: MockConfigEntry, service_info
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    speed = eid(hass, "number", "speed")
    connected = eid(hass, "binary_sensor", "connected")
    assert hass.states.get(speed).state == "0.0"

    coordinator._handle_unavailable(service_info)
    await hass.async_block_till_done()
    assert hass.states.get(speed).state == STATE_UNAVAILABLE
    assert hass.states.get(connected).state == STATE_OFF  # stays available

    coordinator._handle_advertisement(service_info, BluetoothChange.ADVERTISEMENT)
    await hass.async_block_till_done()
    assert hass.states.get(speed).state == "0.0"


async def test_unavailable_ignored_while_connected(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector, service_info
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    await coordinator.client.connect()
    coordinator._handle_unavailable(service_info)
    await hass.async_block_till_done()
    assert hass.states.get(eid(hass, "number", "speed")).state == "0.0"
