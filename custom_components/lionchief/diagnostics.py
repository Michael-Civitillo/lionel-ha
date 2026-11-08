"""Diagnostics support for the Lionel LionChief integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from .lionchief_ble.commands import COMMANDS
from .lionchief_ble.protocol import frame_to_hex
from .models import LionChiefConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LionChiefConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a locomotive.

    The Bluetooth address is intentionally kept: it is needed to make sense of
    protocol captures and is not a secret.
    """
    data = entry.runtime_data
    client = data.client
    service_info = bluetooth.async_last_service_info(hass, client.address, connectable=True)
    identity = data.coordinator.identity
    return {
        "entry": {
            "title": entry.title,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "profile": data.profile.key,
        "identity": identity.as_dict() if identity else None,
        "state": client.state.as_dict(),
        "connected": client.is_connected,
        "available": data.coordinator.available,
        "recent_frames": [frame_to_hex(frame) for frame in client.frames],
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
            }
            if service_info
            else None
        ),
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
