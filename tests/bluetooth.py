"""Bluetooth test helpers.

Adapted from Home Assistant core ``tests/components/bluetooth/__init__.py``
(Apache-2.0), which is not shipped in the custom component test package.
"""

from __future__ import annotations

from typing import Any

from bleak.backends.scanner import AdvertisementData, BLEDevice
from homeassistant.components.bluetooth import (
    MONOTONIC_TIME,
    SOURCE_LOCAL,
    BluetoothServiceInfoBleak,
    async_get_advertisement_callback,
)
from homeassistant.core import HomeAssistant

ADVERTISEMENT_DATA_DEFAULTS: dict[str, Any] = {
    "local_name": "",
    "manufacturer_data": {},
    "service_data": {},
    "service_uuids": [],
    "rssi": -127,
    "platform_data": ((),),
    "tx_power": -127,
}

BLE_DEVICE_DEFAULTS: dict[str, Any] = {
    "name": None,
    "details": None,
}


def generate_advertisement_data(**kwargs: Any) -> AdvertisementData:
    """Generate advertisement data with defaults."""
    new = kwargs.copy()
    for key, value in ADVERTISEMENT_DATA_DEFAULTS.items():
        new.setdefault(key, value)
    return AdvertisementData(**new)


def generate_ble_device(
    address: str | None = None,
    name: str | None = None,
    details: Any | None = None,
    **kwargs: Any,
) -> BLEDevice:
    """Generate a BLEDevice with defaults."""
    new = kwargs.copy()
    if address is not None:
        new["address"] = address
    if name is not None:
        new["name"] = name
    if details is not None:
        new["details"] = details
    for key, value in BLE_DEVICE_DEFAULTS.items():
        new.setdefault(key, value)
    return BLEDevice(**new)


def make_service_info(
    address: str,
    name: str | None,
    service_uuids: list[str],
    *,
    rssi: int = -60,
    connectable: bool = True,
    source: str = SOURCE_LOCAL,
    time: float | None = None,
) -> BluetoothServiceInfoBleak:
    """Build a BluetoothServiceInfoBleak the way the manager would.

    ``time`` defaults to now on Home Assistant's Bluetooth clock.
    """
    advertisement = generate_advertisement_data(
        local_name=name, service_uuids=service_uuids, rssi=rssi
    )
    device = generate_ble_device(address=address, name=name, details={})
    return BluetoothServiceInfoBleak(
        name=name or address,
        address=address,
        rssi=rssi,
        manufacturer_data={},
        service_data={},
        service_uuids=service_uuids,
        source=source,
        device=device,
        advertisement=advertisement,
        connectable=connectable,
        time=MONOTONIC_TIME() if time is None else time,
        tx_power=-127,
        raw=None,
    )


def inject_bluetooth_service_info_bleak(
    hass: HomeAssistant, info: BluetoothServiceInfoBleak
) -> None:
    """Inject an advertisement into the Bluetooth manager."""
    async_get_advertisement_callback(hass)(info)
