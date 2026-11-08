"""Number entities: speed and volumes."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import LionChiefEntity
from .lionchief_ble.client import LionChiefClient
from .lionchief_ble.const import SPEED_MAX, SPEED_MIN
from .lionchief_ble.models import SoundChannel, TrainState
from .models import LionChiefConfigEntry
from .profiles import Profile


@dataclass(frozen=True, kw_only=True)
class LionChiefNumberDescription(NumberEntityDescription):
    """Describe a LionChief number entity."""

    value_fn: Callable[[TrainState], int | None]
    set_fn: Callable[[LionChiefClient, int], Awaitable[None]]
    max_fn: Callable[[Profile], int] | None = None
    supported_fn: Callable[[Profile], bool] = lambda _profile: True


def _sound_volume(channel: SoundChannel, key: str) -> LionChiefNumberDescription:
    return LionChiefNumberDescription(
        key=key,
        translation_key=key,
        entity_category=EntityCategory.CONFIG,
        native_min_value=0,
        native_step=1,
        mode=NumberMode.SLIDER,
        value_fn=lambda state: state.sound_volumes.get(channel),
        set_fn=lambda client, value: client.set_sound_volume(channel, value),
        max_fn=lambda profile: profile.sound_volume_max,
        supported_fn=lambda profile: profile.supports_sound_volumes,
    )


DESCRIPTIONS: tuple[LionChiefNumberDescription, ...] = (
    LionChiefNumberDescription(
        key="speed",
        translation_key="speed",
        native_min_value=SPEED_MIN,
        native_max_value=SPEED_MAX,
        native_step=1,
        mode=NumberMode.SLIDER,
        value_fn=lambda state: state.speed,
        set_fn=lambda client, value: client.set_speed(value),
    ),
    LionChiefNumberDescription(
        key="master_volume",
        translation_key="master_volume",
        entity_category=EntityCategory.CONFIG,
        native_min_value=0,
        native_step=1,
        mode=NumberMode.SLIDER,
        value_fn=lambda state: state.master_volume,
        set_fn=lambda client, value: client.set_master_volume(value),
        max_fn=lambda profile: profile.master_volume_max,
    ),
    _sound_volume(SoundChannel.HORN, "horn_volume"),
    _sound_volume(SoundChannel.BELL, "bell_volume"),
    _sound_volume(SoundChannel.SPEECH, "speech_volume"),
    _sound_volume(SoundChannel.ENGINE, "engine_volume"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LionChiefConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the number entities."""
    data = entry.runtime_data
    async_add_entities(
        LionChiefNumber(data.coordinator, description)
        for description in DESCRIPTIONS
        if description.supported_fn(data.profile)
    )


class LionChiefNumber(LionChiefEntity, NumberEntity):
    """A number controlling the locomotive."""

    entity_description: LionChiefNumberDescription
    _attr_assumed_state = True

    def __init__(self, coordinator, description: LionChiefNumberDescription) -> None:  # type: ignore[no-untyped-def]
        """Initialise the entity."""
        self.entity_description = description
        super().__init__(coordinator, description.key)
        if description.max_fn is not None:
            self._attr_native_max_value = description.max_fn(coordinator.profile)

    @property
    def native_value(self) -> float | None:
        """Return the last known value."""
        value = self.entity_description.value_fn(self.train)
        return None if value is None else float(value)

    async def async_set_native_value(self, value: float) -> None:
        """Send the new value to the locomotive."""
        await self.async_run_command(
            lambda: self.entity_description.set_fn(self.client, round(value))
        )
