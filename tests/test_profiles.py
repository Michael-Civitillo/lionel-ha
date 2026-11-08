"""Tests for capability profiles."""

from __future__ import annotations

from custom_components.lionchief.lionchief_ble.models import DeviceIdentity
from custom_components.lionchief.profiles import (
    DEFAULT_PROFILE,
    PROFILES,
    LocomotiveType,
    resolve_profile,
)


def test_explicit_choice_wins() -> None:
    identity = DeviceIdentity(model_number="LEGACY 1234")
    assert resolve_profile("lionchief", identity).key == "lionchief"
    assert resolve_profile(LocomotiveType.LIONCHIEF_PLUS_2, None).key == "lionchief_plus_2"


def test_auto_uses_identity_hints() -> None:
    assert (
        resolve_profile("auto", DeviceIdentity(model_number="LC+ 2.0 GP38")).key
        == "lionchief_plus_2"
    )
    assert (
        resolve_profile("auto", DeviceIdentity(hardware_revision="Vision Line")).key
        == "legacy_bluetooth"
    )
    assert resolve_profile("auto", DeviceIdentity(model_number="LC-0-1")).key == "lionchief"


def test_auto_without_information_defaults() -> None:
    assert resolve_profile(None, None, None) is DEFAULT_PROFILE
    assert resolve_profile("auto", None, "LC-0-1-0429-754D") is DEFAULT_PROFILE
    assert resolve_profile("bogus", None) is DEFAULT_PROFILE


def test_profile_capabilities() -> None:
    assert not PROFILES["lionchief"].supports_smoke
    assert PROFILES["lionchief_plus_2"].supports_smoke
    assert PROFILES["legacy_bluetooth"].supports_smoke
    assert all(profile.announcements == 6 for profile in PROFILES.values())
