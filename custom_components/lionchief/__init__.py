"""The Lionel LionChief integration.

Setup sequence for one locomotive (``async_setup_entry``):

1. Look the Bluetooth address up in Home Assistant's Bluetooth stack. If no
   adapter or proxy currently sees it, raise ``ConfigEntryNotReady`` so Home
   Assistant retries later (track power is probably off).
2. Create the ``LionChiefClient`` with the user's options and any Device
   Information we stored on an earlier connection.
3. Pick the capability ``Profile`` (which entities exist) from the options and
   the stored identity.
4. Create the ``LionChiefCoordinator``, store everything in ``entry.runtime_data``
   and start the coordinator's subscriptions (client callbacks, advertisements,
   unavailable tracking).
5. Forward the entity platforms; each platform reads ``entry.runtime_data``.
6. Make sure the client is stopped when Home Assistant shuts down.

Nothing connects to the locomotive at setup unless "always connected" is on;
the first command does. See ``docs/architecture.md`` for the full picture.
"""

from __future__ import annotations

import logging

from homeassistant.components import bluetooth
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_ALWAYS_CONNECTED,
    CONF_IDENTITY,
    CONF_IDLE_TIMEOUT,
    CONF_LOCAL_NAME,
    CONF_LOCOMOTIVE_TYPE,
    CONF_RESUME_SPEED,
    DEFAULT_ALWAYS_CONNECTED,
    DEFAULT_IDLE_TIMEOUT,
    DEFAULT_RESUME_SPEED,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import LionChiefCoordinator
from .lionchief_ble.client import LionChiefClient
from .lionchief_ble.models import DeviceIdentity
from .models import LionChiefConfigEntry, LionChiefRuntimeData
from .profiles import resolve_profile
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration level services."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LionChiefConfigEntry) -> bool:
    """Set up a locomotive from a config entry."""
    address: str = entry.data[CONF_ADDRESS].upper()
    ble_device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
    if ble_device is None:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="device_not_found",
            translation_placeholders={"address": address},
        )
    service_info = bluetooth.async_last_service_info(hass, address, connectable=True)
    identity = DeviceIdentity.from_dict(entry.data.get(CONF_IDENTITY))
    options = entry.options
    client = LionChiefClient(
        ble_device,
        service_info.advertisement if service_info else None,
        idle_timeout=float(options.get(CONF_IDLE_TIMEOUT, DEFAULT_IDLE_TIMEOUT)),
        always_connected=bool(options.get(CONF_ALWAYS_CONNECTED, DEFAULT_ALWAYS_CONNECTED)),
        resume_speed=bool(options.get(CONF_RESUME_SPEED, DEFAULT_RESUME_SPEED)),
        identity=identity,
    )
    profile = resolve_profile(
        options.get(CONF_LOCOMOTIVE_TYPE), identity, entry.data.get(CONF_LOCAL_NAME)
    )
    coordinator = LionChiefCoordinator(hass, entry, client, profile)
    entry.runtime_data = LionChiefRuntimeData(
        client=client, coordinator=coordinator, profile=profile
    )
    entry.async_on_unload(coordinator.async_start())

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _async_stop(_: Event) -> None:
        await client.stop()

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop))

    if client.always_connected:
        entry.async_create_background_task(
            hass, _async_initial_connect(client), f"{DOMAIN}_{address}_connect"
        )
    return True


async def _async_initial_connect(client: LionChiefClient) -> None:
    """Open the connection in the background when "always connected" is on."""
    try:
        await client.connect()
    except Exception as err:
        _LOGGER.debug("%s: Initial connection failed: %s", client.name, err)


async def async_unload_entry(hass: HomeAssistant, entry: LionChiefConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok and (data := getattr(entry, "runtime_data", None)) is not None:
        await data.client.stop()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: LionChiefConfigEntry) -> None:
    """Allow the locomotive to be discovered again after the entry is removed."""
    bluetooth.async_rediscover_address(hass, entry.data[CONF_ADDRESS])
