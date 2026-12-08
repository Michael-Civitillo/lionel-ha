"""Diagnostics support for the Lionel LionChief integration.

The download is what people attach to bug and compatibility reports, so it
contains everything needed to understand a locomotive we have never seen:
the advertisement, which adapters hear it, the GATT table, the identity
strings and the recent raw frames.

The Bluetooth address is intentionally kept: it is needed to make sense of
protocol captures and is not a secret.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components import bluetooth
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from . import client_settings
from .lionchief_ble.commands import COMMANDS
from .lionchief_ble.protocol import frame_to_hex
from .models import LionChiefConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LionChiefConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a locomotive."""
    address: str = entry.data[CONF_ADDRESS]
    diagnostics: dict[str, Any] = {
        "entry": {
            "title": entry.title,
            "state": entry.state.value,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "bluetooth": _bluetooth_diagnostics(hass, address),
        "known_commands": [
            {
                "key": spec.key,
                "opcode": f"{spec.opcode:02X}",
                "arguments": spec.arguments,
                "confidence": spec.confidence,
                "source": spec.source,
            }
            for spec in COMMANDS
        ],
    }
    # runtime_data only exists while the entry is loaded.
    if (data := getattr(entry, "runtime_data", None)) is None:
        return diagnostics
    client = data.client
    identity = data.coordinator.identity
    diagnostics.update(
        {
            "profile": data.profile.key,
            "settings": client_settings(entry.options),
            "identity": identity.as_dict() if identity else None,
            "available": data.coordinator.available,
            "connected": client.is_connected,
            "user_disconnected": client.user_disconnected,
            "supported": client.supported,
            "state": client.state.as_dict(),
            "recent_frames": [frame_to_hex(frame) for frame in client.frames],
            "gatt": client.gatt,
        }
    )
    return diagnostics


def _bluetooth_diagnostics(hass: HomeAssistant, address: str) -> dict[str, Any]:
    """Describe the adapters and what they hear of the locomotive."""
    service_info = bluetooth.async_last_service_info(hass, address, connectable=False)
    return {
        "adapters_that_can_connect": bluetooth.async_scanner_count(hass, connectable=True),
        "adapters": bluetooth.async_scanner_count(hass, connectable=False),
        # Every adapter or proxy that currently hears the locomotive.
        "heard_by": [
            {
                "source": device.scanner.source,
                "name": device.scanner.name,
                "connectable": device.scanner.connectable,
                "rssi": device.advertisement.rssi,
            }
            for device in bluetooth.async_scanner_devices_by_address(
                hass, address, connectable=False
            )
        ],
        "advertisement": (
            {
                "name": service_info.name,
                "source": service_info.source,
                "rssi": service_info.rssi,
                "connectable": service_info.connectable,
                "service_uuids": list(service_info.service_uuids),
                "manufacturer_data": {
                    str(key): value.hex() for key, value in service_info.manufacturer_data.items()
                },
                "service_data": {
                    key: value.hex() for key, value in service_info.service_data.items()
                },
            }
            if service_info
            else None
        ),
    }
