"""Runtime data types for the Lionel LionChief integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry

from .lionchief_ble.client import LionChiefClient
from .profiles import Profile

if TYPE_CHECKING:
    from .coordinator import LionChiefCoordinator


@dataclass
class LionChiefRuntimeData:
    """Objects shared by all platforms of one locomotive.

    Stored on ``entry.runtime_data`` by ``async_setup_entry``; every platform's
    ``async_setup_entry`` reads it instead of using ``hass.data``.
    ``applied_options`` is a copy of the options the client currently runs
    with, so the update listener can tell what changed.
    """

    client: LionChiefClient
    coordinator: LionChiefCoordinator
    profile: Profile
    applied_options: dict[str, Any] = field(default_factory=dict)


type LionChiefConfigEntry = ConfigEntry[LionChiefRuntimeData]
