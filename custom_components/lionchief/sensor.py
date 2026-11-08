"""Sensors: signal strength and the last raw status frame.

Both are diagnostics and disabled by default. The last frame sensor exists for
protocol discovery on locomotives we do not fully understand yet: enable it,
operate the train with the official remote or app connected through Home
Assistant, and watch what the locomotive reports.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LionChiefCoordinator
from .entity import LionChiefEntity
from .lionchief_ble.protocol import frame_to_hex
from .models import LionChiefConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LionChiefConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the diagnostic sensors."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities([LionChiefRssiSensor(coordinator), LionChiefLastFrameSensor(coordinator)])


class LionChiefRssiSensor(LionChiefEntity, SensorEntity):
    """Received signal strength of the locomotive's advertisements."""

    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "signal_strength"

    def __init__(self, coordinator: LionChiefCoordinator) -> None:
        """Initialise the entity."""
        super().__init__(coordinator, "rssi")

    @property
    def native_value(self) -> int | None:
        """Return the RSSI of the last advertisement seen."""
        return self.train.rssi


class LionChiefLastFrameSensor(LionChiefEntity, SensorEntity):
    """Most recent raw status frame, for protocol discovery."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "last_frame"

    def __init__(self, coordinator: LionChiefCoordinator) -> None:
        """Initialise the entity."""
        super().__init__(coordinator, "last_frame")

    @property
    def native_value(self) -> str | None:
        """Return the last frame as hex, e.g. ``00 81 02 0C 02 03 0C 0D``."""
        frame = self.train.last_frame
        return frame_to_hex(frame) if frame else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the decoded status when the frame could be decoded."""
        status = self.train.last_status
        return {"decoded": status.as_dict() if status else None}
