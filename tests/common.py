"""Home Assistant test helpers, from whichever test package is installed.

Home Assistant 2026.11 and newer publish their test helpers as
``pytest-homeassistant``. Older releases are tested with the community package
``pytest-homeassistant-custom-component``. Tests import the helpers from here
so that the same test suite runs against both.
"""

from __future__ import annotations

try:
    from pytest_homeassistant.common import (
        MockConfigEntry,
        async_capture_events,
        async_fire_time_changed,
    )
    from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
    from pytest_homeassistant.typing import ClientSessionGenerator
except ImportError:  # Home Assistant older than 2026.11
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        async_capture_events,
        async_fire_time_changed,
    )
    from pytest_homeassistant_custom_component.components.diagnostics import (
        get_diagnostics_for_config_entry,
    )
    from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

__all__ = [
    "ClientSessionGenerator",
    "MockConfigEntry",
    "async_capture_events",
    "async_fire_time_changed",
    "get_diagnostics_for_config_entry",
]
