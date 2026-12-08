"""Select entities: direction and sound pitches.

Direction is the one select every locomotive has. The pitch selects map the
protocol's -2..+2 range onto words, one per sound channel (horn, bell, speech,
engine). They are disabled by default because pitch support has not been
verified on every model, and only created when the profile supports pitch.

Adding a select: follow ``LionChiefPitchDescription`` (a description plus the
value mapping), add ``name`` and ``state`` translations for every option to
``strings.json``/``translations/en.json``, an icon to ``icons.json`` and the
entity to ``EXPECTED`` in ``tests/test_entities.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LionChiefCoordinator
from .entity import LionChiefEntity
from .lionchief_ble.models import Direction, SoundChannel
from .models import LionChiefConfigEntry

# The client runs one Bluetooth operation at a time itself.
PARALLEL_UPDATES = 0

# Option keys are translated through strings.json ("entity.select.direction.state").
DIRECTION_OPTIONS: dict[str, Direction] = {
    "forward": Direction.FORWARD,
    "reverse": Direction.REVERSE,
}
PITCH_OPTIONS: dict[str, int] = {
    "lowest": -2,
    "low": -1,
    "normal": 0,
    "high": 1,
    "highest": 2,
}
_PITCH_BY_VALUE = {value: key for key, value in PITCH_OPTIONS.items()}


@dataclass(frozen=True, kw_only=True)
class LionChiefPitchDescription(SelectEntityDescription):
    """Describe a pitch select; ``channel`` is the sound whose pitch it changes."""

    channel: SoundChannel


def _pitch(channel: SoundChannel, key: str) -> LionChiefPitchDescription:
    """Build the description for one sound channel's pitch."""
    return LionChiefPitchDescription(
        key=key,
        translation_key=key,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        options=list(PITCH_OPTIONS),
        channel=channel,
    )


PITCH_DESCRIPTIONS: tuple[LionChiefPitchDescription, ...] = (
    _pitch(SoundChannel.HORN, "horn_pitch"),
    _pitch(SoundChannel.BELL, "bell_pitch"),
    _pitch(SoundChannel.SPEECH, "speech_pitch"),
    _pitch(SoundChannel.ENGINE, "engine_pitch"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LionChiefConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the direction select and, when supported, the pitch selects."""
    data = entry.runtime_data
    entities: list[SelectEntity] = [LionChiefDirectionSelect(data.coordinator)]
    if data.profile.supports_pitch:
        entities.extend(
            LionChiefPitchSelect(data.coordinator, description)
            for description in PITCH_DESCRIPTIONS
        )
    async_add_entities(entities)


class LionChiefDirectionSelect(LionChiefEntity, SelectEntity):
    """Travel direction (Forward / Reverse)."""

    _attr_assumed_state = True
    _attr_translation_key = "direction"
    _attr_options = list(DIRECTION_OPTIONS)

    def __init__(self, coordinator: LionChiefCoordinator) -> None:
        """Initialise the entity."""
        super().__init__(coordinator, "direction")

    @property
    def current_option(self) -> str:
        """Return the last known direction."""
        return "reverse" if self.train.direction == Direction.REVERSE else "forward"

    async def async_select_option(self, option: str) -> None:
        """Change direction. The locomotive handles slowing down and reversing itself."""
        direction = DIRECTION_OPTIONS[option]
        await self.async_run_command(lambda: self.client.set_direction(direction))


class LionChiefPitchSelect(LionChiefEntity, SelectEntity):
    """Pitch of one sound channel."""

    entity_description: LionChiefPitchDescription
    _attr_assumed_state = True

    def __init__(
        self, coordinator: LionChiefCoordinator, description: LionChiefPitchDescription
    ) -> None:
        """Initialise the entity."""
        self.entity_description = description
        super().__init__(coordinator, description.key)

    @property
    def current_option(self) -> str | None:
        """Return the last known pitch (None until it was set or read)."""
        pitch = self.train.sound_pitches.get(self.entity_description.channel)
        return None if pitch is None else _PITCH_BY_VALUE.get(pitch)

    async def async_select_option(self, option: str) -> None:
        """Change the pitch."""
        pitch = PITCH_OPTIONS[option]
        channel = self.entity_description.channel
        await self.async_run_command(lambda: self.client.set_sound_pitch(channel, pitch))
