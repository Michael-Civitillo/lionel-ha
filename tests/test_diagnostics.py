"""Tests for diagnostics."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from tests import ADDRESS, NAME
from tests.fake_ble import FakeConnector


async def test_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    setup_entry: MockConfigEntry,
    connector: FakeConnector,
) -> None:
    await setup_entry.runtime_data.client.set_speed(9)
    connector.client.simulate_notification(bytes.fromhex("0081020902030C0D"))

    result = await get_diagnostics_for_config_entry(hass, hass_client, setup_entry)

    assert result["entry"]["title"] == NAME
    assert result["entry"]["data"]["address"] == ADDRESS
    assert result["profile"] == "lionchief"
    assert result["identity"]["model_number"] == "LC-TEST"
    assert result["state"]["speed"] == 9
    assert result["state"]["direction"] == "reverse"
    assert result["connected"] is True
    assert result["available"] is True
    assert result["recent_frames"] == ["00 81 02 09 02 03 0C 0D"]
    assert result["advertisement"]["name"] == NAME
    assert result["advertisement"]["rssi"] == -60
    assert any(cmd["key"] == "speed" and cmd["opcode"] == "45" for cmd in result["known_commands"])
