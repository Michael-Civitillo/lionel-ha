"""Tests for the integration services."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import yaml

from custom_components.lionchief.const import DOMAIN
from custom_components.lionchief.lionchief_ble.protocol import announce_frame, horn_frame
from tests import ADDRESS
from tests.fake_ble import FakeConnector


def device_id(hass: HomeAssistant) -> str:
    device = dr.async_get(hass).async_get_device(connections={(dr.CONNECTION_BLUETOOTH, ADDRESS)})
    assert device is not None
    return device.id


async def test_services_registered(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    for service in ("horn", "announce", "send_command"):
        assert hass.services.has_service(DOMAIN, service)


async def test_horn_by_device(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    await hass.services.async_call(
        DOMAIN, "horn", {"device_id": device_id(hass), "duration": 0.1}, blocking=True
    )
    assert connector.client.writes == [horn_frame(True), horn_frame(False)]


async def test_announce_by_entity(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    entity_id = er.async_get(hass).async_get_entity_id("number", DOMAIN, f"{ADDRESS}_speed")
    await hass.services.async_call(
        DOMAIN, "announce", {"entity_id": entity_id, "index": 3}, blocking=True
    )
    assert connector.client.writes == [announce_frame(3)]


async def test_send_command(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    await hass.services.async_call(
        DOMAIN,
        "send_command",
        {"device_id": device_id(hass), "command": "0x52", "data": "01"},
        blocking=True,
    )
    assert connector.client.writes == [bytes.fromhex("005201AD")]

    await hass.services.async_call(
        DOMAIN, "send_command", {"device_id": device_id(hass), "command": "4b"}, blocking=True
    )
    assert connector.client.writes[-1] == bytes.fromhex("004BB5")


@pytest.mark.parametrize(
    "data",
    [
        {"command": "zz"},
        {"command": "52 01"},
        {"command": "52", "data": "xyz"},
    ],
)
async def test_send_command_invalid(
    hass: HomeAssistant, setup_entry: MockConfigEntry, data: dict
) -> None:
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "send_command", {"device_id": device_id(hass), **data}, blocking=True
        )


async def test_service_without_matching_target(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "horn", {"duration": 0.1}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "horn", {"device_id": "does-not-exist", "duration": 0.1}, blocking=True
        )


def test_services_yaml_matches_translations() -> None:
    """services.yaml and strings.json must describe the same services and fields."""
    component = Path(__file__).resolve().parent.parent / "custom_components" / "lionchief"
    services = yaml.safe_load((component / "services.yaml").read_text())
    strings = json.loads((component / "strings.json").read_text())
    translations = json.loads((component / "translations" / "en.json").read_text())
    assert strings == translations
    assert set(services) == {"horn", "announce", "send_command"} == set(strings["services"])
    for name, service in services.items():
        # hassfest only allows entity filters on targets; devices and areas still
        # resolve through the entities they contain.
        assert service["target"] == {"entity": {"integration": DOMAIN}}
        described = strings["services"][name]
        assert described["name"] and described["description"]
        assert set(service.get("fields", {})) == set(described.get("fields", {}))
        for field in service.get("fields", {}).values():
            assert "selector" in field
