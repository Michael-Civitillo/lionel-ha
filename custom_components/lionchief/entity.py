"""Base entity for the Lionel LionChief integration.

Every entity inherits from ``LionChiefEntity``, which provides:

* a stable unique id ``<bluetooth address>_<key>`` (never change existing keys,
  it would orphan users' entities);
* the translation key (defaults to the key) so names come from ``strings.json``;
* the device registry entry shared by all entities of one locomotive, filled
  with the model/firmware/serial read from the locomotive when available;
* availability that follows the coordinator (advertising or connected);
* ``async_run_command`` which runs a client call with a timeout and turns any
  Bluetooth failure into a ``HomeAssistantError`` with a translated message.

A new entity therefore only needs to read ``self.train`` for its state and call
``await self.async_run_command(lambda: self.client.set_x(...))`` to act.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging
from typing import Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import LionChiefCoordinator
from .lionchief_ble.client import LionChiefClient
from .lionchief_ble.exceptions import LionChiefError
from .lionchief_ble.models import TrainState
from .profiles import Profile

_LOGGER = logging.getLogger(__name__)

# A command may need to (re)connect first, which can take several seconds.
COMMAND_TIMEOUT = 30


class LionChiefEntity(CoordinatorEntity[LionChiefCoordinator]):
    """Common behaviour for all locomotive entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: LionChiefCoordinator, key: str) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{coordinator.address}_{key}"
        if not getattr(self, "_attr_translation_key", None):
            self._attr_translation_key = key
        identity = coordinator.identity
        self._attr_device_info = DeviceInfo(
            connections={(dr.CONNECTION_BLUETOOTH, coordinator.address)},
            name=coordinator.config_entry.title,
            manufacturer=(identity.manufacturer_name if identity else None) or MANUFACTURER,
            model=(identity.model_number if identity else None) or coordinator.profile.name,
            sw_version=identity.firmware_revision if identity else None,
            hw_version=identity.hardware_revision if identity else None,
            serial_number=identity.serial_number if identity else None,
        )

    @property
    def client(self) -> LionChiefClient:
        """Return the BLE client."""
        return self.coordinator.client

    @property
    def train(self) -> TrainState:
        """Return the last known locomotive state."""
        return self.coordinator.client.state

    @property
    def profile(self) -> Profile:
        """Return the capability profile."""
        return self.coordinator.profile

    @property
    def available(self) -> bool:
        """Return True while the locomotive is reachable."""
        return super().available and self.coordinator.available

    async def async_run_command(
        self, command: Callable[[], Awaitable[Any]], *, max_seconds: float = COMMAND_TIMEOUT
    ) -> None:
        """Run a client command, translating BLE failures into HA errors."""
        await async_run_client_command(self.client, command, max_seconds=max_seconds)


async def async_run_client_command(
    client: LionChiefClient,
    command: Callable[[], Awaitable[Any]],
    *,
    max_seconds: float = COMMAND_TIMEOUT,
) -> None:
    """Run a client command, translating BLE failures into HA errors."""
    try:
        async with asyncio.timeout(max_seconds):
            await command()
    except TimeoutError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="command_timeout",
            translation_placeholders={"name": client.name},
        ) from err
    except LionChiefError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="command_failed",
            translation_placeholders={"name": client.name, "error": str(err)},
        ) from err
    except Exception as err:  # bleak raises many different error types
        _LOGGER.debug("%s: Command failed: %s", client.name, err)
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="command_failed",
            translation_placeholders={"name": client.name, "error": str(err)},
        ) from err
