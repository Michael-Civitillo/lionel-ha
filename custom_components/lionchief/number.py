"""Number entities: speed and volumes.

Adding a number entity: append a ``LionChiefNumberDescription`` to ``DESCRIPTIONS``
(key, how to read the value from ``TrainState``, which client method sets it, and
optionally the profile dependent maximum and support check), then add its name
to ``strings.json``/``translations/en.json`` and its icon to ``icons.json``, and
list it in ``EXPECTED`` in ``tests/test_entities.py``.
"""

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

from .coordinator import LionChiefCoordinator
from .entity import LionChiefEntity
from .lionchief_ble.client import LionChiefClient
from .lionchief_ble.const import SPEED_MAX, SPEED_MIN
from .lionchief_ble.models import SoundChannel, TrainState
from .models import LionChiefConfigEntry
from .profiles import Profile

# The client runs one Bluetooth operation at a time itself.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class LionChiefNumberDescription(NumberEntityDescription):
    """Describe a LionChief number entity.

    ``value_fn`` reads the current value from the locomotive state (``None`` when
    it was never set), ``set_fn`` sends a new value through the client,
    ``max_fn`` lets the maximum depend on the locomotive profile and
    ``supported_fn`` decides whether the entity exists for a profile.
    """

    value_fn: Callable[[TrainState], int | None]
    set_fn: Callable[[LionChiefClient, int], Awaitable[None]]
    max_fn: Callable[[Profile], int] | None = None
    supported_fn: Callable[[Profile], bool] = lambda _profile: True


def _sound_volume(channel: SoundChannel, key: str) -> LionChiefNumberDescription:
    """Build the description for one sound channel volume (horn, bell, ...)."""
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
    # The main control: raw speed steps, exactly what the locomotive understands.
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
    """Create the number entities the locomotive's profile supports."""
    data = entry.runtime_data
    async_add_entities(
        LionChiefNumber(data.coordinator, description)
        for description in DESCRIPTIONS
        if description.supported_fn(data.profile)
    )


class LionChiefNumber(LionChiefEntity, NumberEntity):
    """A number controlling the locomotive."""

    entity_description: LionChiefNumberDescription
    # The locomotive does not confirm most commands; we show what we last sent.
    _attr_assumed_state = True

    def __init__(
        self, coordinator: LionChiefCoordinator, description: LionChiefNumberDescription
    ) -> None:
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
