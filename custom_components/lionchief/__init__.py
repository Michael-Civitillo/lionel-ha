"""The Lionel LionChief integration.

Setup sequence for one locomotive (``async_setup_entry``):

1. Look the Bluetooth address up in Home Assistant's Bluetooth stack. The entry
   loads even when no adapter sees the locomotive right now (track power off,
   remote switched on): its entities are then unavailable until it advertises.
   A placeholder device object stands in until the first advertisement.
2. Create the ``LionChiefClient`` with the user's options (``client_settings``)
   and any Device Information stored on an earlier connection.
3. Pick the capability ``Profile`` (which entities exist) from the options and
   the stored identity.
4. Create the ``LionChiefCoordinator`` and store everything in
   ``entry.runtime_data``.
5. Forward the entity platforms; each platform reads ``entry.runtime_data``.
6. Start the coordinator (client callbacks, advertisements, the presence check)
   and make sure the client is stopped when Home Assistant shuts down.

Changing an option does not reload the entry: ``_async_update_listener`` hands
the new settings to the running client, so a moving train keeps moving. Only
the options in ``entity_settings`` (they decide which entities exist) reload,
and only once that is safe (``LionChiefCoordinator.async_reload_when_safe``).

Nothing connects to the locomotive at setup unless "always connected" is on;
the first command does. See ``docs/architecture.md`` for the full picture.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from bleak.backends.device import BLEDevice
from homeassistant.components import bluetooth
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_ALWAYS_CONNECTED,
    CONF_ANNOUNCEMENT_COUNT,
    CONF_CHECKSUM_MODE,
    CONF_IDENTITY,
    CONF_IDLE_TIMEOUT,
    CONF_LOCAL_NAME,
    CONF_LOCOMOTIVE_TYPE,
    CONF_RESUME_SPEED,
    CONF_SEND_DISCONNECT_NOTICE,
    CONF_SYNC_STATE,
    CONF_WRITE_MODE,
    DEFAULT_ALWAYS_CONNECTED,
    DEFAULT_CHECKSUM_MODE,
    DEFAULT_IDLE_TIMEOUT,
    DEFAULT_RESUME_SPEED,
    DEFAULT_SEND_DISCONNECT_NOTICE,
    DEFAULT_SYNC_STATE,
    DEFAULT_WRITE_MODE,
    DOMAIN,
    ISSUE_NO_CONNECTABLE_ADAPTER,
    ISSUE_UNSUPPORTED_DEVICE,
    PLATFORMS,
)
from .coordinator import LionChiefCoordinator
from .lionchief_ble.client import LionChiefClient
from .lionchief_ble.models import DeviceIdentity
from .models import LionChiefConfigEntry, LionChiefRuntimeData
from .profiles import LocomotiveType, Profile, resolve_profile
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def client_settings(options: Mapping[str, Any]) -> dict[str, Any]:
    """Return the ``LionChiefClient`` settings for the given entry options.

    Used when the client is created and whenever the options change
    (``LionChiefClient.configure``), so both paths always agree.
    """
    return {
        "idle_timeout": float(options.get(CONF_IDLE_TIMEOUT, DEFAULT_IDLE_TIMEOUT)),
        "always_connected": bool(options.get(CONF_ALWAYS_CONNECTED, DEFAULT_ALWAYS_CONNECTED)),
        "resume_speed": bool(options.get(CONF_RESUME_SPEED, DEFAULT_RESUME_SPEED)),
        "write_mode": options.get(CONF_WRITE_MODE, DEFAULT_WRITE_MODE),
        "checksum_mode": options.get(CONF_CHECKSUM_MODE, DEFAULT_CHECKSUM_MODE),
        "send_disconnect_notice": bool(
            options.get(CONF_SEND_DISCONNECT_NOTICE, DEFAULT_SEND_DISCONNECT_NOTICE)
        ),
        "sync_state": bool(options.get(CONF_SYNC_STATE, DEFAULT_SYNC_STATE)),
    }


def entity_settings(options: Mapping[str, Any], profile: Profile) -> tuple[str, int]:
    """Return the option values that decide which entities exist.

    A change in any of them needs a reload. Missing options count as their
    default, so saving the form unchanged for the first time does not reload.
    """
    return (
        str(options.get(CONF_LOCOMOTIVE_TYPE, LocomotiveType.AUTO)),
        int(options.get(CONF_ANNOUNCEMENT_COUNT, profile.announcements)),
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration level services."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LionChiefConfigEntry) -> bool:
    """Set up a locomotive from a config entry."""
    address: str = entry.data[CONF_ADDRESS].upper()
    ble_device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
    seen = ble_device is not None
    if ble_device is None:
        # Not seen by an adapter that can connect right now. Load anyway: the
        # coordinator swaps in the real device object as soon as it advertises.
        _LOGGER.debug("%s is not seen by a connectable adapter yet", address)
        ble_device = BLEDevice(address, entry.data.get(CONF_LOCAL_NAME) or entry.title, {})
    service_info = bluetooth.async_last_service_info(hass, address, connectable=True)
    identity = DeviceIdentity.from_dict(entry.data.get(CONF_IDENTITY))
    client = LionChiefClient(
        ble_device,
        service_info.advertisement if service_info else None,
        identity=identity,
        **client_settings(entry.options),
    )
    profile = resolve_profile(
        entry.options.get(CONF_LOCOMOTIVE_TYPE), identity, entry.data.get(CONF_LOCAL_NAME)
    )
    coordinator = LionChiefCoordinator(hass, entry, client, profile, seen=seen)
    entry.runtime_data = LionChiefRuntimeData(
        client=client,
        coordinator=coordinator,
        profile=profile,
        applied_options=dict(entry.options),
    )

    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        # Home Assistant does not call async_unload_entry after a failed setup.
        await client.stop()
        raise

    entry.async_on_unload(coordinator.async_start())
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    async def _async_stop(_: Event) -> None:
        await client.stop()

    # Not async_listen_once: once that listener has fired, removing it on
    # unload logs an error.
    entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _async_stop))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: LionChiefConfigEntry) -> None:
    """Apply changed options to the running locomotive.

    Also called when only the entry data changed (the stored identity); then
    there is nothing to do.
    """
    data = entry.runtime_data
    old_options, new_options = data.applied_options, dict(entry.options)
    if new_options == old_options:
        return
    data.applied_options = new_options
    # Apply the client settings right away, even when a reload follows: the
    # reload may wait a long time for the train to stop.
    data.client.configure(**client_settings(new_options))
    if entity_settings(new_options, data.profile) != entity_settings(old_options, data.profile):
        # Entities have to be added or removed. A reload releases the
        # connection, so it waits until that is safe.
        data.coordinator.async_reload_when_safe()
        return
    if data.client.always_connected and data.coordinator.available:
        data.client.async_request_connect(reset_backoff=True)


async def async_unload_entry(hass: HomeAssistant, entry: LionChiefConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok and (data := getattr(entry, "runtime_data", None)) is not None:
        await data.client.stop()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: LionChiefConfigEntry) -> None:
    """Clean up after a removed locomotive and allow it to be discovered again."""
    for key in (ISSUE_UNSUPPORTED_DEVICE, ISSUE_NO_CONNECTABLE_ADAPTER):
        ir.async_delete_issue(hass, DOMAIN, f"{key}_{entry.entry_id}")
    bluetooth.async_rediscover_address(hass, entry.data[CONF_ADDRESS])
