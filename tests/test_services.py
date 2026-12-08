"""Tests for the integration services."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
import pytest
import yaml

from custom_components.lionchief import services as services_module
from custom_components.lionchief.const import CONF_LOCAL_NAME, DOMAIN
from custom_components.lionchief.entity import COMMAND_TIMEOUT
from custom_components.lionchief.lionchief_ble.protocol import (
    announce_frame,
    build_frame,
    horn_frame,
)
from tests import LIONCHIEF_SERVICE_UUIDS, NAME
from tests.bluetooth import inject_bluetooth_service_info_bleak, make_service_info
from tests.common import MockConfigEntry
from tests.conftest import TEST_OPTIONS
from tests.fake_ble import FakeConnector
from tests.helpers import device_entry, entity_id

OTHER_ADDRESS = "11:22:33:44:55:66"
OTHER_NAME = "LC-0-1-0429-5566"


async def call(hass: HomeAssistant, service: str, entry: MockConfigEntry, **data: object) -> None:
    """Call one of the integration's services for a locomotive's device."""
    await hass.services.async_call(
        DOMAIN, service, {"device_id": device_entry(hass, entry).id, **data}, blocking=True
    )


async def add_second_locomotive(hass: HomeAssistant, *, advertising: bool) -> MockConfigEntry:
    """Set up another locomotive, advertising or switched off."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=OTHER_ADDRESS,
        title=OTHER_NAME,
        data={CONF_ADDRESS: OTHER_ADDRESS, CONF_LOCAL_NAME: OTHER_NAME},
        options=dict(TEST_OPTIONS),
    )
    entry.add_to_hass(hass)
    if advertising:
        inject_bluetooth_service_info_bleak(
            hass, make_service_info(OTHER_ADDRESS, OTHER_NAME, LIONCHIEF_SERVICE_UUIDS)
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_services_registered(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    for service in ("horn", "announce", "send_command"):
        assert hass.services.has_service(DOMAIN, service)


async def test_horn_by_device(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    await call(hass, "horn", setup_entry, duration=0.1)
    assert connector.client.writes == [horn_frame(True), horn_frame(False)]


async def test_horn_allows_for_the_whole_blast(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """A long blast must not run into the command timeout."""
    with patch.object(services_module, "async_run_client_command", new=AsyncMock()) as run:
        await call(hass, "horn", setup_entry, duration=8)
    assert run.await_args.kwargs["max_seconds"] == COMMAND_TIMEOUT + 8


async def test_announce_by_entity(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    await hass.services.async_call(
        DOMAIN,
        "announce",
        {"entity_id": entity_id(hass, "number", "speed"), "index": 3},
        blocking=True,
    )
    assert connector.client.writes == [announce_frame(3)]


async def test_send_command(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    await call(hass, "send_command", setup_entry, command="0x52", data="01")
    assert connector.client.writes == [bytes.fromhex("005201AD")]

    await call(hass, "send_command", setup_entry, command="4b")
    assert connector.client.writes[-1] == bytes.fromhex("004BB5")

    # Argument bytes may also be given as a list of numbers.
    await call(hass, "send_command", setup_entry, command="44", data=[1, 14, 254])
    assert connector.client.writes[-1] == build_frame(0x44, 1, 14, 254)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"command": "zz"}, "Invalid hex bytes"),
        ({"command": "52 01"}, "exactly one byte"),
        ({"command": "52", "data": "xyz"}, "Invalid hex bytes"),
        ({"command": "52", "data": [1, 300]}, "list values must be bytes"),
        # YAML without quotes: 0x52 arrives as the number 82.
        ({"command": 82}, "The command field must be hex text"),
        ({"command": "52", "data": 1}, "The data field must be hex text"),
        ({"command": "60"}, "Command 60 is refused because it"),
    ],
)
async def test_send_command_invalid(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    connector: FakeConnector,
    data: dict,
    message: str,
) -> None:
    with pytest.raises(ServiceValidationError, match=message):
        await call(hass, "send_command", setup_entry, **data)
    assert connector.clients == [], "nothing may be sent for an invalid command"


async def test_service_without_matching_target(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    with pytest.raises(ServiceValidationError, match="No LionChief locomotive matched"):
        await hass.services.async_call(DOMAIN, "horn", {"duration": 0.1}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "horn", {"device_id": "does-not-exist", "duration": 0.1}, blocking=True
        )


async def test_service_on_unavailable_locomotive(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    """A locomotive that is switched off fails fast instead of trying to connect."""
    setup_entry.runtime_data.coordinator._async_set_seen(False)
    with pytest.raises(HomeAssistantError, match=f"Not available right now: {NAME}\\."):
        await call(hass, "horn", setup_entry, duration=0.1)
    assert connector.calls == 0


async def test_service_names_every_unavailable_locomotive(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    setup_entry.runtime_data.coordinator._async_set_seen(False)
    other = await add_second_locomotive(hass, advertising=False)
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            DOMAIN,
            "announce",
            {"device_id": [device_entry(hass, setup_entry).id, device_entry(hass, other).id]},
            blocking=True,
        )
    assert err.value.translation_placeholders == {"name": ", ".join(sorted((NAME, OTHER_NAME)))}
    assert connector.calls == 0


async def test_service_on_several_locomotives(
    hass: HomeAssistant, setup_entry: MockConfigEntry, connector: FakeConnector
) -> None:
    """Every available target gets the command; unavailable ones are skipped."""
    other = await add_second_locomotive(hass, advertising=True)
    off = MockConfigEntry(
        domain=DOMAIN,
        unique_id="22:33:44:55:66:77",
        title="Switched off",
        data={CONF_ADDRESS: "22:33:44:55:66:77"},
        options=dict(TEST_OPTIONS),
    )
    off.add_to_hass(hass)
    assert await hass.config_entries.async_setup(off.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        DOMAIN,
        "announce",
        {
            "device_id": [
                device_entry(hass, setup_entry).id,
                device_entry(hass, other).id,
                device_entry(hass, off).id,
            ],
            "index": 2,
        },
        blocking=True,
    )
    assert sorted(client.address for client in connector.clients) == sorted(
        [setup_entry.data[CONF_ADDRESS], OTHER_ADDRESS]
    )
    assert all(client.writes == [announce_frame(2)] for client in connector.clients)


async def test_extract_entry_ids_on_older_home_assistant(hass: HomeAssistant) -> None:
    """Home Assistant 2025.8 and 2025.9 take ``hass`` as the first argument."""
    service_call = ServiceCall(hass, DOMAIN, "horn", {})
    extract = AsyncMock(return_value={"entry"})
    with (
        patch.object(services_module, "_EXTRACT_TAKES_HASS", True),
        patch.object(services_module, "async_extract_config_entry_ids", new=extract),
    ):
        assert await services_module._async_extract_entry_ids(service_call) == {"entry"}
    extract.assert_awaited_once_with(hass, service_call)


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
