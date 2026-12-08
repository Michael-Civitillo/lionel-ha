"""Sensors: signal strength, Bluetooth adapter and the last raw status frame.

All of them are diagnostics and disabled by default.

* Signal strength and adapter describe the latest advertisement heard by an
  adapter that can connect (the one Home Assistant would use to control the
  locomotive). Home Assistant does not report advertisements that only differ
  in signal strength, so these sensors are polled every ``SCAN_INTERVAL``.
  Polling only reads Home Assistant's Bluetooth stack; nothing is sent to the
  locomotive. A connected locomotive stops advertising and Home Assistant
  then forgets it, so the sensors keep the last advertisement the
  coordinator heard.
* The last frame sensor exists for protocol discovery on locomotives we do not
  fully understand yet: enable it, operate the train with the official remote
  or app connected through Home Assistant, and watch what the locomotive
  reports.

Adding an advertisement sensor: append a ``LionChiefAdvertisementDescription``
to ``ADVERTISEMENT_DESCRIPTIONS`` with a ``value_fn``, then add the name to
``strings.json``/``translations/en.json``, the icon to ``icons.json`` and the
entity to ``EXPECTED`` in ``tests/test_entities.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .coordinator import LionChiefCoordinator, adapter_name
from .entity import LionChiefEntity
from .lionchief_ble.protocol import frame_to_hex
from .models import LionChiefConfigEntry

# How often the advertisement sensors read the Bluetooth stack.
SCAN_INTERVAL = timedelta(seconds=30)
# Updates only read local data; nothing waits on the locomotive.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class LionChiefAdvertisementDescription(SensorEntityDescription):
    """Describe a sensor that reads the latest advertisement.

    ``value_fn`` receives Home Assistant and the advertisement.
    """

    value_fn: Callable[[HomeAssistant, BluetoothServiceInfoBleak], StateType]


ADVERTISEMENT_DESCRIPTIONS: tuple[LionChiefAdvertisementDescription, ...] = (
    LionChiefAdvertisementDescription(
        key="rssi",
        translation_key="signal_strength",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda _hass, info: info.rssi,
    ),
    # Which adapter or proxy hears the locomotive best. Helps to place
    # proxies: the locomotive is controlled through one that can hear it.
    LionChiefAdvertisementDescription(
        key="adapter",
        translation_key="adapter",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda hass, info: adapter_name(hass, info.source),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LionChiefConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the diagnostic sensors."""
    coordinator = entry.runtime_data.coordinator
    entities: list[SensorEntity] = [
        LionChiefAdvertisementSensor(coordinator, description)
        for description in ADVERTISEMENT_DESCRIPTIONS
    ]
    entities.append(LionChiefLastFrameSensor(coordinator))
    async_add_entities(entities)


class LionChiefAdvertisementSensor(LionChiefEntity, SensorEntity):
    """A value from the latest advertisement, polled from the Bluetooth stack."""

    entity_description: LionChiefAdvertisementDescription

    def __init__(
        self, coordinator: LionChiefCoordinator, description: LionChiefAdvertisementDescription
    ) -> None:
        """Initialise the entity."""
        self.entity_description = description
        super().__init__(coordinator, description.key)

    @property
    def should_poll(self) -> bool:
        """Poll, because advertisements that only change in strength are not reported."""
        return True

    async def async_update(self) -> None:
        """Do nothing; ``native_value`` reads the Bluetooth stack when the state is written.

        Overrides the coordinator refresh: polling must not touch the locomotive.
        """

    @property
    def native_value(self) -> StateType:
        """Return the value from the latest advertisement, if there is one."""
        info = (
            bluetooth.async_last_service_info(self.hass, self.coordinator.address, connectable=True)
            or self.coordinator.last_service_info
        )
        return None if info is None else self.entity_description.value_fn(self.hass, info)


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
