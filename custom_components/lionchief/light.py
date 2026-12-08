"""Light entity: the headlight.

Modelled as a light (on/off only, no brightness) so it works with light scenes,
voice assistants and "turn off all lights" automations.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import LightEntity
from homeassistant.components.light.const import ColorMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LionChiefCoordinator
from .entity import LionChiefEntity
from .models import LionChiefConfigEntry

# The client runs one Bluetooth operation at a time itself.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LionChiefConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the headlight entity."""
    async_add_entities([LionChiefHeadlight(entry.runtime_data.coordinator)])


class LionChiefHeadlight(LionChiefEntity, LightEntity):
    """The locomotive headlight (on/off only)."""

    _attr_assumed_state = True
    _attr_translation_key = "headlight"
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}

    def __init__(self, coordinator: LionChiefCoordinator) -> None:
        """Initialise the entity."""
        super().__init__(coordinator, "headlight")

    @property
    def is_on(self) -> bool | None:
        """Return the last known state (None until the first command)."""
        return self.train.lights

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the headlight on."""
        await self.async_run_command(lambda: self.client.set_lights(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the headlight off."""
        await self.async_run_command(lambda: self.client.set_lights(False))
