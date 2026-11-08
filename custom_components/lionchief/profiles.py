"""Capability profiles for the different Lionel Bluetooth locomotive families.

Everything public about the protocol was captured from first generation
LionChief engines. Newer families (LionChief Plus 2.0, the 2023+ "Bluetooth
5.0" sets, Legacy engines with Bluetooth) are expected to speak the same base
protocol with extra commands. Profiles decide which entities are created and
which experimental commands are offered, so adding a newly decoded engine is a
table entry rather than a code change.

To add a family: add a ``LocomotiveType`` value, a ``Profile`` in ``PROFILES``,
a ``_MODEL_HINTS`` entry so it is recognised automatically, the option label in
``strings.json`` (``selector.locomotive_type.options``) and a row in
``docs/compatibility.md``. Gate family specific entities with
``supported_fn=lambda profile: profile.<flag>`` in the platform files.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from .lionchief_ble.const import MASTER_VOLUME_MAX, SOUND_VOLUME_MAX
from .lionchief_ble.models import DeviceIdentity, LocalNameInfo


class LocomotiveType(StrEnum):
    """User selectable locomotive family."""

    AUTO = "auto"
    LIONCHIEF = "lionchief"
    LIONCHIEF_PLUS_2 = "lionchief_plus_2"
    LEGACY_BLUETOOTH = "legacy_bluetooth"


@dataclass(frozen=True, slots=True)
class Profile:
    """Capabilities of a locomotive family."""

    key: str
    name: str
    announcements: int
    supports_smoke: bool
    supports_pitch: bool = True
    supports_sound_volumes: bool = True
    sound_volume_max: int = SOUND_VOLUME_MAX
    master_volume_max: int = MASTER_VOLUME_MAX


PROFILES: dict[str, Profile] = {
    LocomotiveType.LIONCHIEF: Profile(
        key=LocomotiveType.LIONCHIEF,
        name="LionChief",
        announcements=6,
        supports_smoke=False,
    ),
    LocomotiveType.LIONCHIEF_PLUS_2: Profile(
        key=LocomotiveType.LIONCHIEF_PLUS_2,
        name="LionChief Plus 2.0",
        announcements=6,
        supports_smoke=True,
    ),
    LocomotiveType.LEGACY_BLUETOOTH: Profile(
        key=LocomotiveType.LEGACY_BLUETOOTH,
        name="Legacy (Bluetooth)",
        announcements=6,
        supports_smoke=True,
    ),
}

DEFAULT_PROFILE = PROFILES[LocomotiveType.LIONCHIEF]

# Substrings of the Device Information model number that hint at a family.
# Community reports extend this table; see docs/compatibility.md.
_MODEL_HINTS: tuple[tuple[str, str], ...] = (
    ("LC+", LocomotiveType.LIONCHIEF_PLUS_2),
    ("LC PLUS", LocomotiveType.LIONCHIEF_PLUS_2),
    ("LIONCHIEF PLUS", LocomotiveType.LIONCHIEF_PLUS_2),
    ("PLUS 2", LocomotiveType.LIONCHIEF_PLUS_2),
    ("LEGACY", LocomotiveType.LEGACY_BLUETOOTH),
    ("VISION", LocomotiveType.LEGACY_BLUETOOTH),
)


def resolve_profile(
    locomotive_type: str | None,
    identity: DeviceIdentity | None = None,
    local_name: str | None = None,
) -> Profile:
    """Pick the profile for a locomotive.

    An explicit user choice always wins. Otherwise the Device Information
    strings and the advertised name are inspected, falling back to the first
    generation LionChief profile.
    """
    if (
        locomotive_type
        and locomotive_type != LocomotiveType.AUTO
        and (profile := PROFILES.get(locomotive_type)) is not None
    ):
        return profile
    if identity is not None:
        haystack = " ".join(
            value.upper() for value in (identity.model_number, identity.hardware_revision) if value
        )
        for hint, key in _MODEL_HINTS:
            if hint in haystack:
                return PROFILES[key]
    # The advertised name fields are kept for future heuristics; nothing is
    # known about their meaning yet, so they do not influence the result.
    LocalNameInfo.parse(local_name)
    return DEFAULT_PROFILE
