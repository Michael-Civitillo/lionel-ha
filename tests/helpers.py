"""Small lookups shared by the Home Assistant tests."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.lionchief.const import DOMAIN
from tests import ADDRESS


def entity_id(hass: HomeAssistant, platform: str, key: str, address: str = ADDRESS) -> str:
    """Return the entity id of the locomotive entity with the given key."""
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{address}_{key}")
    assert found is not None, f"{platform} {key} is not registered"
    return found


def device_entry(hass: HomeAssistant, entry: ConfigEntry) -> dr.DeviceEntry:
    """Return the device of a locomotive's config entry (there is exactly one)."""
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1
    return devices[0]


async def wait_for(condition: Callable[[], object], max_seconds: float = 2.0) -> None:
    """Wait until ``condition`` is true.

    The client runs its reconnects in its own tasks, which
    ``hass.async_block_till_done()`` does not wait for.
    """
    async with asyncio.timeout(max_seconds):
        while not condition():
            await asyncio.sleep(0.005)
