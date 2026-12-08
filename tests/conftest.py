"""Shared fixtures.

``setup_entry`` is the usual starting point for Home Assistant tests: the
Bluetooth integration with a mocked adapter, the locomotive advertising and
the integration loaded. Commands go to a ``FakeConnector`` (``connector``)
that records every write.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Generator
from typing import Any
from unittest.mock import MagicMock, patch

from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
import pytest

from custom_components.lionchief.const import (
    CONF_HORN_PULSE_DURATION,
    CONF_IDLE_TIMEOUT,
    CONF_LOCAL_NAME,
    CONF_SYNC_STATE,
    DOMAIN,
)
from custom_components.lionchief.lionchief_ble import client as client_module
from tests import ADDRESS, LIONCHIEF_SERVICE_UUIDS, NAME
from tests.bluetooth import inject_bluetooth_service_info_bleak, make_service_info
from tests.common import MockConfigEntry
from tests.fake_ble import FakeConnector

# Options of the test locomotive. Syncing the state after connecting is
# switched off so the tests can compare the exact frames that were written;
# tests that need it switch it back on.
TEST_OPTIONS: dict[str, Any] = {
    CONF_IDLE_TIMEOUT: 0,
    CONF_HORN_PULSE_DURATION: 0.01,
    CONF_SYNC_STATE: False,
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable loading custom integrations in all tests."""


@pytest.fixture(autouse=True)
def fast_timers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shrink the client's waits so the tests run in milliseconds."""
    monkeypatch.setattr(client_module, "RECONNECT_DELAY", 0.01)
    monkeypatch.setattr(client_module, "RECONNECT_MAX_DELAY", 0.02)
    monkeypatch.setattr(client_module, "RETRY_BACKOFF", 0.001)
    monkeypatch.setattr(client_module, "CONNECT_REQUEST_BACKOFF", 0.05)
    monkeypatch.setattr(client_module, "CONNECT_REQUEST_MAX_BACKOFF", 0.2)
    monkeypatch.setattr(client_module, "TEARDOWN_STEP_TIMEOUT", 0.2)
    monkeypatch.setattr(client_module, "STOP_TIMEOUT", 0.5)


@pytest.fixture(name="enable_bluetooth")
async def mock_enable_bluetooth(
    hass: HomeAssistant,
    mock_bleak_scanner_start: MagicMock,
    mock_bluetooth_adapters: None,
) -> AsyncGenerator[None]:
    """Set up the bluetooth integration with a mocked adapter."""
    entry = MockConfigEntry(domain="bluetooth", unique_id="00:00:00:00:00:01")
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.fixture
def connector() -> Generator[FakeConnector]:
    """Replace establish_connection with a fake that records writes."""
    fake = FakeConnector()
    with patch("custom_components.lionchief.lionchief_ble.client.establish_connection", new=fake):
        yield fake


@pytest.fixture
def service_info() -> BluetoothServiceInfoBleak:
    """Return a LionChief advertisement."""
    return make_service_info(ADDRESS, NAME, LIONCHIEF_SERVICE_UUIDS)


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a config entry for the test locomotive."""
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=ADDRESS,
        title=NAME,
        data={CONF_ADDRESS: ADDRESS, CONF_LOCAL_NAME: NAME},
        options=dict(TEST_OPTIONS),
    )


@pytest.fixture
async def setup_entry(
    hass: HomeAssistant,
    enable_bluetooth: None,
    connector: FakeConnector,
    service_info: BluetoothServiceInfoBleak,
    mock_config_entry: MockConfigEntry,
) -> MockConfigEntry:
    """Set up the integration with the locomotive visible."""
    mock_config_entry.add_to_hass(hass)
    inject_bluetooth_service_info_bleak(hass, service_info)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    return mock_config_entry
