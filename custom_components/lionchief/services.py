"""Integration level services (horn, announce, send_command).

Services are registered once per Home Assistant instance (``async_setup``) and
target locomotives through the usual entity/device/area/label selectors. The
target is resolved to config entries with ``async_extract_config_entry_ids``,
so any entity of a locomotive can be used as the target.

To add a service: add the name and field constants to ``const.py``, a schema and
handler here, register it in ``async_setup_services``, describe it in
``services.yaml`` and ``strings.json``, give it an icon in ``icons.json`` and add
a test in ``tests/test_services.py``.
"""

from __future__ import annotations

import asyncio
from functools import partial
import logging

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_extract_config_entry_ids
import voluptuous as vol

from .const import (
    ATTR_COMMAND,
    ATTR_DATA,
    ATTR_DURATION,
    ATTR_INDEX,
    DEFAULT_HORN_PULSE_DURATION,
    DOMAIN,
    SERVICE_ANNOUNCE,
    SERVICE_HORN,
    SERVICE_SEND_COMMAND,
)
from .entity import async_run_client_command
from .lionchief_ble.const import ANNOUNCEMENT_MAX, ANNOUNCEMENT_RANDOM
from .lionchief_ble.protocol import parse_hex_bytes
from .models import LionChiefRuntimeData

_LOGGER = logging.getLogger(__name__)

HORN_SCHEMA = vol.Schema(
    {
        **cv.ENTITY_SERVICE_FIELDS,
        vol.Optional(ATTR_DURATION, default=DEFAULT_HORN_PULSE_DURATION): vol.All(
            vol.Coerce(float), vol.Range(min=0.1, max=10)
        ),
    }
)
ANNOUNCE_SCHEMA = vol.Schema(
    {
        **cv.ENTITY_SERVICE_FIELDS,
        vol.Optional(ATTR_INDEX, default=ANNOUNCEMENT_RANDOM): vol.All(
            vol.Coerce(int), vol.Range(min=ANNOUNCEMENT_RANDOM, max=ANNOUNCEMENT_MAX)
        ),
    }
)
SEND_COMMAND_SCHEMA = vol.Schema(
    {
        **cv.ENTITY_SERVICE_FIELDS,
        vol.Required(ATTR_COMMAND): cv.string,
        vol.Optional(ATTR_DATA, default=""): cv.string,
    }
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the services once."""
    if hass.services.has_service(DOMAIN, SERVICE_HORN):
        return
    hass.services.async_register(DOMAIN, SERVICE_HORN, _async_handle_horn, schema=HORN_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_ANNOUNCE, _async_handle_announce, schema=ANNOUNCE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SEND_COMMAND, _async_handle_send_command, schema=SEND_COMMAND_SCHEMA
    )


async def _async_targets(call: ServiceCall) -> list[LionChiefRuntimeData]:
    """Resolve the targeted locomotives from devices, entities, areas or labels."""
    hass = call.hass
    entry_ids = await async_extract_config_entry_ids(call)
    targets: list[LionChiefRuntimeData] = []
    for entry_id in entry_ids:
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is not None and entry.domain == DOMAIN and entry.state is ConfigEntryState.LOADED:
            targets.append(entry.runtime_data)
    if not targets:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_target")
    return targets


async def _async_handle_horn(call: ServiceCall) -> None:
    duration: float = call.data[ATTR_DURATION]
    targets = await _async_targets(call)
    await asyncio.gather(
        *(
            async_run_client_command(target.client, partial(target.client.horn_pulse, duration))
            for target in targets
        )
    )


async def _async_handle_announce(call: ServiceCall) -> None:
    index: int = call.data[ATTR_INDEX]
    targets = await _async_targets(call)
    await asyncio.gather(
        *(
            async_run_client_command(target.client, partial(target.client.announce, index))
            for target in targets
        )
    )


async def _async_handle_send_command(call: ServiceCall) -> None:
    try:
        opcode_bytes = parse_hex_bytes(call.data[ATTR_COMMAND])
        arguments = parse_hex_bytes(call.data[ATTR_DATA])
    except ValueError as err:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_hex",
            translation_placeholders={"error": str(err)},
        ) from err
    if len(opcode_bytes) != 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_hex",
            translation_placeholders={"error": "command must be exactly one byte"},
        )
    opcode = opcode_bytes[0]
    targets = await _async_targets(call)
    await asyncio.gather(
        *(
            async_run_client_command(
                target.client, partial(target.client.send_raw, opcode, *arguments)
            )
            for target in targets
        )
    )
