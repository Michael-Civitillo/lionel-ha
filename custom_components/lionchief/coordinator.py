"""Push coordinator that bridges the BLE client and Home Assistant.

There is no polling. The client fires a callback whenever the locomotive state
changes (a command was sent or a status frame arrived) and the coordinator
passes it to the entities with ``async_set_updated_data``.

The coordinator also owns everything that needs Home Assistant APIs but relates
to the locomotive as a whole:

* availability: the locomotive is available while it advertises or while we are
  connected (a connected locomotive does not advertise);
* fresh ``BLEDevice`` objects and RSSI from every advertisement;
* the ``lionchief_frame`` event for every status notification;
* persisting the Device Information strings in the config entry and on the
  device registry entry once they have been read.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    ATTR_ADDRESS,
    ATTR_DEVICE_ID,
    ATTR_FRAME,
    ATTR_OPCODE,
    ATTR_PARSED,
    CONF_IDENTITY,
    DOMAIN,
    EVENT_FRAME,
)
from .lionchief_ble.client import LionChiefClient
from .lionchief_ble.models import DeviceIdentity, StatusUpdate, TrainState, UnknownFrame
from .lionchief_ble.protocol import frame_to_hex
from .profiles import Profile

if TYPE_CHECKING:
    from .models import LionChiefConfigEntry

_LOGGER = logging.getLogger(__name__)


class LionChiefCoordinator(DataUpdateCoordinator[TrainState]):
    """Fan out client state changes to entities and track availability."""

    config_entry: LionChiefConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: LionChiefConfigEntry,
        client: LionChiefClient,
        profile: Profile,
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=None,
        )
        self.client = client
        self.profile = profile
        self.address = client.address
        # Entities read state straight from the client; ``data`` is the same object.
        self.data = client.state
        # True while Home Assistant's Bluetooth stack sees the locomotive advertising.
        # Setup only succeeds when the device was found, so it starts True.
        self._seen = True

    @property
    def available(self) -> bool:
        """Return True while the locomotive is reachable."""
        return self._seen or self.client.is_connected

    @property
    def identity(self) -> DeviceIdentity | None:
        """Return the device identity from the client or the stored entry data."""
        if self.client.identity is not None:
            return self.client.identity
        return DeviceIdentity.from_dict(self.config_entry.data.get(CONF_IDENTITY))

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Subscribe to client and Bluetooth events; returns an unsubscribe callable.

        Called once from ``async_setup_entry`` and undone automatically when the
        entry unloads (``entry.async_on_unload``).
        """
        unsubscribers = [
            self.client.register_callback(self._handle_state),
            self.client.register_frame_callback(self._handle_frame),
            self.client.register_identity_callback(self._handle_identity),
            bluetooth.async_register_callback(
                self.hass,
                self._handle_advertisement,
                BluetoothCallbackMatcher(address=self.address),
                BluetoothScanningMode.PASSIVE,
            ),
            bluetooth.async_track_unavailable(
                self.hass, self._handle_unavailable, self.address, connectable=True
            ),
        ]

        @callback
        def _unsubscribe() -> None:
            for unsubscribe in unsubscribers:
                unsubscribe()

        return _unsubscribe

    @callback
    def _handle_state(self, state: TrainState) -> None:
        self.async_set_updated_data(state)

    @callback
    def _handle_advertisement(
        self, service_info: BluetoothServiceInfoBleak, change: BluetoothChange
    ) -> None:
        self.client.set_ble_device_and_advertisement_data(
            service_info.device, service_info.advertisement
        )
        if not self._seen:
            _LOGGER.debug("%s: Locomotive is back", self.address)
            self._seen = True
            self.async_set_updated_data(self.client.state)
        self.client.async_request_connect()

    @callback
    def _handle_unavailable(self, _service_info: BluetoothServiceInfoBleak) -> None:
        if self.client.is_connected:
            # No advertisements are expected while we hold the connection.
            return
        _LOGGER.debug("%s: Locomotive is no longer seen", self.address)
        self._seen = False
        self.async_set_updated_data(self.client.state)

    @callback
    def _handle_frame(self, raw: bytes, parsed: StatusUpdate | UnknownFrame) -> None:
        device = dr.async_get(self.hass).async_get_device(
            connections={(dr.CONNECTION_BLUETOOTH, self.address)}
        )
        data: dict[str, Any] = {
            ATTR_ADDRESS: self.address,
            ATTR_DEVICE_ID: device.id if device else None,
            ATTR_FRAME: frame_to_hex(raw),
            ATTR_OPCODE: raw[1] if len(raw) > 1 else None,
            ATTR_PARSED: parsed.as_dict() if isinstance(parsed, StatusUpdate) else None,
        }
        self.hass.bus.async_fire(EVENT_FRAME, data)

    @callback
    def _handle_identity(self, identity: DeviceIdentity) -> None:
        """Persist the Device Information strings and show them on the device."""
        entry = self.config_entry
        if entry.data.get(CONF_IDENTITY) != identity.as_dict():
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_IDENTITY: identity.as_dict()}
            )
        if identity.is_empty:
            return
        registry = dr.async_get(self.hass)
        device = registry.async_get_device(connections={(dr.CONNECTION_BLUETOOTH, self.address)})
        if device is None:
            return
        registry.async_update_device(
            device.id,
            model=identity.model_number or device.model,
            sw_version=identity.firmware_revision or device.sw_version,
            hw_version=identity.hardware_revision or device.hw_version,
            serial_number=identity.serial_number or device.serial_number,
            manufacturer=identity.manufacturer_name or device.manufacturer,
        )
