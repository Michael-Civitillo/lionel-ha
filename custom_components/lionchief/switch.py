"""Switch entities: bell, horn and smoke."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import LionChiefEntity
from .lionchief_ble.client import LionChiefClient
from .lionchief_ble.models import TrainState
from .models import LionChiefConfigEntry
from .profiles import Profile


@dataclass(frozen=True, kw_only=True)
class LionChiefSwitchDescription(SwitchEntityDescription):
    """Describe a LionChief switch."""

    value_fn: Callable[[TrainState], bool | None]
    set_fn: Callable[[LionChiefClient, bool], Awaitable[None]]
    supported_fn: Callable[[Profile], bool] = lambda _profile: True


DESCRIPTIONS: tuple[LionChiefSwitchDescription, ...] = (
    LionChiefSwitchDescription(
        key="bell",
        translation_key="bell",
        value_fn=lambda state: state.bell,
        set_fn=lambda client, on: client.set_bell(on),
    ),
    LionChiefSwitchDescription(
        key="horn",
        translation_key="horn",
        value_fn=lambda state: state.horn,
        set_fn=lambda client, on: client.set_horn(on),
    ),
    LionChiefSwitchDescription(
        key="smoke",
        translation_key="smoke",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        value_fn=lambda state: state.smoke,
        set_fn=lambda client, on: client.set_smoke(on),
        supported_fn=lambda profile: profile.supports_smoke,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LionChiefConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switch entities."""
    data = entry.runtime_data
    async_add_entities(
        LionChiefSwitch(data.coordinator, description)
        for description in DESCRIPTIONS
        if description.supported_fn(data.profile)
    )


class LionChiefSwitch(LionChiefEntity, SwitchEntity):
    """A switch controlling a locomotive sound or accessory."""

    entity_description: LionChiefSwitchDescription
    _attr_assumed_state = True

    def __init__(self, coordinator, description: LionChiefSwitchDescription) -> None:  # type: ignore[no-untyped-def]
        """Initialise the entity."""
        self.entity_description = description
        super().__init__(coordinator, description.key)

    @property
    def is_on(self) -> bool | None:
        """Return the last known state."""
        return self.entity_description.value_fn(self.train)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        await self.async_run_command(lambda: self.entity_description.set_fn(self.client, True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self.async_run_command(lambda: self.entity_description.set_fn(self.client, False))
