"""Tests for diagnostics."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.core import HomeAssistant

from custom_components.lionchief.diagnostics import async_get_config_entry_diagnostics
from tests import ADDRESS, NAME
from tests.common import ClientSessionGenerator, MockConfigEntry, get_diagnostics_for_config_entry
from tests.fake_ble import FakeConnector


async def test_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    setup_entry: MockConfigEntry,
    connector: FakeConnector,
) -> None:
    client = setup_entry.runtime_data.client
    await client.set_speed(9)
    await client.wait_until_synced()
    connector.client.simulate_notification(bytes.fromhex("0081020902030C0D"))

    result = await get_diagnostics_for_config_entry(hass, hass_client, setup_entry)

    assert result["entry"]["title"] == NAME
    assert result["entry"]["state"] == "loaded"
    assert result["entry"]["data"]["address"] == ADDRESS
    assert result["profile"] == "lionchief"
    assert result["settings"]["write_mode"] == "auto"
    assert result["settings"]["sync_state"] is False
    assert result["identity"]["model_number"] == "LC-TEST"
    assert result["state"]["speed"] == 9
    assert result["state"]["direction"] == "reverse"
    assert result["connected"] is True
    assert result["available"] is True
    assert result["supported"] is True
    assert result["user_disconnected"] is False
    assert result["recent_frames"] == ["00 81 02 09 02 03 0C 0D"]
    assert any(service["uuid"].startswith("e20a39f4") for service in result["gatt"])
    bluetooth = result["bluetooth"]
    assert bluetooth["advertisement"]["name"] == NAME
    assert bluetooth["advertisement"]["rssi"] == -60
    assert bluetooth["adapters_that_can_connect"] >= 1
    assert isinstance(bluetooth["heard_by"], list)
    assert any(cmd["key"] == "speed" and cmd["opcode"] == "45" for cmd in result["known_commands"])


async def test_diagnostics_list_every_adapter_that_hears_it(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    shelly = SimpleNamespace(
        scanner=SimpleNamespace(
            source="AA:BB:CC:00:00:01", name="Shelly Plus 1", connectable=False
        ),
        advertisement=SimpleNamespace(rssi=-80),
    )
    with patch(
        "custom_components.lionchief.diagnostics.bluetooth.async_scanner_devices_by_address",
        return_value=[shelly],
    ) as lookup:
        result = await async_get_config_entry_diagnostics(hass, setup_entry)
    lookup.assert_called_once_with(hass, ADDRESS, connectable=False)
    assert result["bluetooth"]["heard_by"] == [
        {"source": "AA:BB:CC:00:00:01", "name": "Shelly Plus 1", "connectable": False, "rssi": -80}
    ]


async def test_diagnostics_of_an_entry_that_is_not_loaded(
    hass: HomeAssistant, enable_bluetooth: None, mock_config_entry: MockConfigEntry
) -> None:
    """A failed setup must still produce diagnostics instead of an error."""
    mock_config_entry.add_to_hass(hass)
    result = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    assert result["entry"]["state"] == "not_loaded"
    assert result["bluetooth"]["advertisement"] is None
    assert "state" not in result
