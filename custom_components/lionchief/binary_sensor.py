"""Binary sensor: whether Home Assistant currently holds the Bluetooth connection.

Useful for automations ("the remote cannot be used while this is on") and for
troubleshooting. It stays available even when the locomotive is away so it can
show "disconnected" instead of "unavailable".
"""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LionChiefCoordinator
from .entity import LionChiefEntity
from .models import LionChiefConfigEntry

# Nothing is polled; state comes from the coordinator.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LionChiefConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the connection binary sensor."""
    async_add_entities([LionChiefConnectedSensor(entry.runtime_data.coordinator)])


class LionChiefConnectedSensor(LionChiefEntity, BinarySensorEntity):
    """Whether Home Assistant currently holds a connection to the locomotive."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "connected"

    def __init__(self, coordinator: LionChiefCoordinator) -> None:
        """Initialise the entity."""
        super().__init__(coordinator, "connected")

    @property
    def available(self) -> bool:
        """Always available so "disconnected" is shown while the train is away."""
        return True

    @property
    def is_on(self) -> bool:
        """Return True while connected."""
        return self.client.is_connected
