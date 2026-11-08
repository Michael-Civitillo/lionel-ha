"""Runtime data types for the Lionel LionChief integration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry

from .lionchief_ble.client import LionChiefClient
from .profiles import Profile

if TYPE_CHECKING:
    from .coordinator import LionChiefCoordinator


@dataclass
class LionChiefRuntimeData:
    """Objects shared by all platforms of one locomotive."""

    client: LionChiefClient
    coordinator: LionChiefCoordinator
    profile: Profile


type LionChiefConfigEntry = ConfigEntry[LionChiefRuntimeData]
