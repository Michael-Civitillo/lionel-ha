"""Button entities: stop, horn blast, announcements, disconnect."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_ANNOUNCEMENT_COUNT,
    CONF_HORN_PULSE_DURATION,
    DEFAULT_HORN_PULSE_DURATION,
    MAX_ANNOUNCEMENT_COUNT,
)
from .coordinator import LionChiefCoordinator
from .entity import LionChiefEntity
from .lionchief_ble.client import LionChiefClient
from .models import LionChiefConfigEntry


@dataclass(frozen=True, kw_only=True)
class LionChiefButtonDescription(ButtonEntityDescription):
    """Describe a LionChief button."""

    press_fn: Callable[[LionChiefClient, LionChiefConfigEntry], Awaitable[None]]


def _horn_blast(client: LionChiefClient, entry: LionChiefConfigEntry) -> Awaitable[None]:
    duration = float(entry.options.get(CONF_HORN_PULSE_DURATION, DEFAULT_HORN_PULSE_DURATION))
    return client.horn_pulse(duration)


DESCRIPTIONS: tuple[LionChiefButtonDescription, ...] = (
    LionChiefButtonDescription(
        key="stop",
        translation_key="stop",
        press_fn=lambda client, _entry: client.stop_train(),
    ),
    LionChiefButtonDescription(
        key="horn_blast",
        translation_key="horn_blast",
        press_fn=_horn_blast,
    ),
    LionChiefButtonDescription(
        key="announce_random",
        translation_key="announce_random",
        press_fn=lambda client, _entry: client.announce(0),
    ),
    LionChiefButtonDescription(
        key="disconnect",
        translation_key="disconnect",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client, _entry: client.disconnect(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LionChiefConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the button entities."""
    data = entry.runtime_data
    entities: list[ButtonEntity] = [
        LionChiefButton(data.coordinator, description) for description in DESCRIPTIONS
    ]
    count = int(entry.options.get(CONF_ANNOUNCEMENT_COUNT, data.profile.announcements))
    count = max(0, min(count, MAX_ANNOUNCEMENT_COUNT))
    entities.extend(
        LionChiefAnnouncementButton(data.coordinator, index) for index in range(1, count + 1)
    )
    async_add_entities(entities)


class LionChiefButton(LionChiefEntity, ButtonEntity):
    """A momentary action on the locomotive."""

    entity_description: LionChiefButtonDescription

    def __init__(
        self, coordinator: LionChiefCoordinator, description: LionChiefButtonDescription
    ) -> None:
        """Initialise the entity."""
        self.entity_description = description
        super().__init__(coordinator, description.key)

    async def async_press(self) -> None:
        """Run the action."""
        await self.async_run_command(
            lambda: self.entity_description.press_fn(self.client, self.coordinator.config_entry)
        )


class LionChiefAnnouncementButton(LionChiefEntity, ButtonEntity):
    """Play a specific announcement; which phrase plays depends on the model."""

    _attr_translation_key = "announcement"
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: LionChiefCoordinator, index: int) -> None:
        """Initialise the entity."""
        self._index = index
        self._attr_translation_placeholders = {"number": str(index)}
        super().__init__(coordinator, f"announcement_{index}")

    async def async_press(self) -> None:
        """Play the announcement."""
        await self.async_run_command(lambda: self.client.announce(self._index))
