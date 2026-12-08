"""Integration level services (horn, announce, send_command).

Services are registered once per Home Assistant instance (``async_setup``) and
target locomotives through the usual entity/device/area/label selectors. The
target is resolved to config entries with ``async_extract_config_entry_ids``,
so any entity of a locomotive can be used as the target.

Locomotives that are not available (switched off, out of range) are skipped,
like Home Assistant skips unavailable entities; a call that matches only
unavailable locomotives fails with a message saying so instead of trying to
connect for half a minute.

To add a service: add the name and field constants to ``const.py``, a schema and
handler here, register it in ``async_setup_services``, describe it in
``services.yaml`` and ``strings.json``, give it an icon in ``icons.json`` and add
a test in ``tests/test_services.py``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from functools import partial
import inspect
import logging
from typing import Any, cast

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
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
from .entity import COMMAND_TIMEOUT, async_run_client_command
from .lionchief_ble.commands import RISKY_OPCODES
from .lionchief_ble.const import ANNOUNCEMENT_MAX, ANNOUNCEMENT_RANDOM
from .lionchief_ble.protocol import parse_hex_bytes
from .models import LionChiefRuntimeData

_LOGGER = logging.getLogger(__name__)

# Home Assistant 2025.8 and 2025.9 take ``hass`` as the first argument;
# 2025.10 deprecated it and later releases removed it.
_EXTRACT_TAKES_HASS = "hass" in inspect.signature(async_extract_config_entry_ids).parameters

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
# Numbers are accepted by the schema only so the handler can explain the
# problem: YAML reads an unquoted 0x52 as the number 82, and an unquoted 10
# could mean hex or decimal. Lists of numbers are plain byte values.
SEND_COMMAND_SCHEMA = vol.Schema(
    {
        **cv.ENTITY_SERVICE_FIELDS,
        vol.Required(ATTR_COMMAND): vol.Any(str, int),
        vol.Optional(ATTR_DATA, default=""): vol.Any(str, int, [int]),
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


async def _async_extract_entry_ids(call: ServiceCall) -> set[str]:
    """Return the ids of the config entries the call targets."""
    if _EXTRACT_TAKES_HASS:
        entry_ids: set[str] = await cast(Any, async_extract_config_entry_ids)(call.hass, call)
        return entry_ids
    return await async_extract_config_entry_ids(call)


async def _async_targets(call: ServiceCall) -> list[LionChiefRuntimeData]:
    """Resolve the targeted locomotives that are available right now."""
    hass = call.hass
    targets: list[LionChiefRuntimeData] = []
    for entry_id in await _async_extract_entry_ids(call):
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is not None and entry.domain == DOMAIN and entry.state is ConfigEntryState.LOADED:
            targets.append(entry.runtime_data)
    if not targets:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_target")
    available = [target for target in targets if target.coordinator.available]
    if not available:
        names = sorted(target.coordinator.locomotive_name for target in targets)
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="not_available",
            translation_placeholders={"name": ", ".join(names)},
        )
    for target in targets:
        if not target.coordinator.available:
            _LOGGER.debug("Skipping %s: not available", target.coordinator.locomotive_name)
    return available


async def _async_run_on_all(
    targets: list[LionChiefRuntimeData],
    command: Callable[[LionChiefRuntimeData], Callable[[], Awaitable[Any]]],
    *,
    max_seconds: float = COMMAND_TIMEOUT,
) -> None:
    """Run a command on every target at once; raise the first error afterwards.

    Waiting for all of them keeps a failing locomotive from leaving the
    others' commands running after the service call has returned.
    """
    results = await asyncio.gather(
        *(
            async_run_client_command(target.coordinator, command(target), max_seconds=max_seconds)
            for target in targets
        ),
        return_exceptions=True,
    )
    for result in results:
        if isinstance(result, BaseException):
            raise result


async def _async_handle_horn(call: ServiceCall) -> None:
    duration: float = call.data[ATTR_DURATION]
    targets = await _async_targets(call)
    await _async_run_on_all(
        targets,
        lambda target: partial(target.client.horn_pulse, duration),
        max_seconds=COMMAND_TIMEOUT + duration,
    )


async def _async_handle_announce(call: ServiceCall) -> None:
    index: int = call.data[ATTR_INDEX]
    targets = await _async_targets(call)
    await _async_run_on_all(targets, lambda target: partial(target.client.announce, index))


def _hex_text(field: str, value: Any) -> bytes:
    """Decode a service field written as hex text, e.g. ``"52"`` or ``"01 0E FE"``."""
    if isinstance(value, list):
        if not all(isinstance(item, int) and 0 <= item <= 0xFF for item in value):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_hex",
                translation_placeholders={"error": "list values must be bytes (0-255)"},
            )
        return bytes(value)
    if not isinstance(value, str):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="command_not_text",
            translation_placeholders={"field": field},
        )
    try:
        return parse_hex_bytes(value)
    except ValueError as err:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_hex",
            translation_placeholders={"error": str(err)},
        ) from err


async def _async_handle_send_command(call: ServiceCall) -> None:
    opcode_bytes = _hex_text(ATTR_COMMAND, call.data[ATTR_COMMAND])
    arguments = _hex_text(ATTR_DATA, call.data[ATTR_DATA])
    if len(opcode_bytes) != 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_hex",
            translation_placeholders={"error": "command must be exactly one byte"},
        )
    opcode = opcode_bytes[0]
    if opcode in RISKY_OPCODES:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="risky_command",
            translation_placeholders={"opcode": f"{opcode:02X}", "reason": RISKY_OPCODES[opcode]},
        )
    targets = await _async_targets(call)
    await _async_run_on_all(
        targets, lambda target: partial(target.client.send_raw, opcode, *arguments)
    )
