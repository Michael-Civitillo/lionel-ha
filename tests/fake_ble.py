"""A fake bleak client used to exercise the LionChief client without hardware."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from bleak.exc import BleakError

from custom_components.lionchief.lionchief_ble.const import (
    CHAR_FIRMWARE_REVISION_UUID,
    CHAR_HARDWARE_REVISION_UUID,
    CHAR_MANUFACTURER_NAME_UUID,
    CHAR_MODEL_NUMBER_UUID,
    CHAR_SERIAL_NUMBER_UUID,
    CHAR_SOFTWARE_REVISION_UUID,
    COMMAND_CHAR_UUID,
    DEVICE_INFORMATION_SERVICE_UUID,
    STATUS_CHAR_UUID,
)

DEFAULT_IDENTITY: dict[str, bytes] = {
    CHAR_MODEL_NUMBER_UUID: b"LC-TEST\x00",
    CHAR_SERIAL_NUMBER_UUID: b"SN123",
    CHAR_FIRMWARE_REVISION_UUID: b"1.2.3",
    CHAR_HARDWARE_REVISION_UUID: b"HW1",
    CHAR_SOFTWARE_REVISION_UUID: b"SW9",
    CHAR_MANUFACTURER_NAME_UUID: b"Lionel LLC",
}


@dataclass(frozen=True)
class FakeCharacteristic:
    """Just enough of a GATT characteristic for the client."""

    uuid: str


class FakeServices:
    """Minimal stand-in for ``BleakGATTServiceCollection``."""

    def __init__(self, characteristics: set[str], services: set[str]) -> None:
        """Initialise with the UUIDs that exist."""
        self._characteristics = {
            uuid.lower(): FakeCharacteristic(uuid.lower()) for uuid in characteristics
        }
        self._services = {uuid.lower() for uuid in services}

    def get_characteristic(self, specifier: Any) -> FakeCharacteristic | None:
        """Look a characteristic up by UUID."""
        return self._characteristics.get(str(specifier).lower())

    def get_service(self, specifier: Any) -> object | None:
        """Look a service up by UUID."""
        return object() if str(specifier).lower() in self._services else None


@dataclass
class FakeBleakClient:
    """Fake bleak client recording writes and simulating notifications."""

    ble_device: Any
    disconnected_callback: Callable[[Any], None] | None = None
    has_command_char: bool = True
    has_status_char: bool = True
    has_device_info: bool = True
    identity: dict[str, bytes] = field(default_factory=lambda: dict(DEFAULT_IDENTITY))
    fail_writes: bool = False
    writes: list[bytes] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    clear_cache_calls: int = 0
    disconnect_calls: int = 0
    notify_handler: Callable[[Any, bytearray], None] | None = None
    _connected: bool = False

    @property
    def address(self) -> str:
        """Return the device address."""
        return self.ble_device.address

    @property
    def is_connected(self) -> bool:
        """Return the connection state."""
        return self._connected

    @property
    def services(self) -> FakeServices:
        """Return the fake GATT database."""
        characteristics = set()
        if self.has_command_char:
            characteristics.add(COMMAND_CHAR_UUID)
        if self.has_status_char:
            characteristics.add(STATUS_CHAR_UUID)
        services = set()
        if self.has_device_info:
            services.add(DEVICE_INFORMATION_SERVICE_UUID)
            characteristics.update(self.identity)
        return FakeServices(characteristics, services)

    async def connect(self, **kwargs: Any) -> bool:
        """Connect."""
        self._connected = True
        return True

    async def disconnect(self) -> bool:
        """Disconnect and fire the disconnect callback like BlueZ does."""
        self.disconnect_calls += 1
        was_connected = self._connected
        self._connected = False
        if was_connected and self.disconnected_callback is not None:
            self.disconnected_callback(self)
        return True

    async def clear_cache(self) -> bool:
        """Record a cache clear."""
        self.clear_cache_calls += 1
        return True

    async def write_gatt_char(self, char: Any, data: bytes, response: bool | None = None) -> None:
        """Record a write."""
        if not self._connected:
            raise BleakError("not connected")
        if self.fail_writes:
            raise BleakError("write failed")
        self.writes.append(bytes(data))

    async def read_gatt_char(self, char: Any) -> bytearray:
        """Return the identity value for a characteristic."""
        if not self._connected:
            raise BleakError("not connected")
        uuid = char.uuid
        self.reads.append(uuid)
        if uuid in self.identity:
            return bytearray(self.identity[uuid])
        raise BleakError("read failed")

    async def start_notify(self, char: Any, handler: Callable[[Any, bytearray], None]) -> None:
        """Register the notification handler."""
        self.notify_handler = handler

    async def stop_notify(self, char: Any) -> None:
        """Unregister the notification handler."""
        self.notify_handler = None

    def simulate_notification(self, data: bytes) -> None:
        """Deliver a notification frame."""
        assert self.notify_handler is not None, "nobody subscribed to notifications"
        self.notify_handler(FakeCharacteristic(STATUS_CHAR_UUID), bytearray(data))

    def simulate_disconnect(self) -> None:
        """Simulate the link dropping."""
        self._connected = False
        if self.disconnected_callback is not None:
            self.disconnected_callback(self)


class FakeConnector:
    """Replacement for ``bleak_retry_connector.establish_connection``."""

    def __init__(self, **client_kwargs: Any) -> None:
        """Remember how new fake clients should behave."""
        self.client_kwargs = client_kwargs
        self.clients: list[FakeBleakClient] = []
        self.fail_next: Exception | None = None

    @property
    def client(self) -> FakeBleakClient:
        """Return the most recently created client."""
        return self.clients[-1]

    async def __call__(
        self,
        client_class: Any,
        device: Any,
        name: str,
        disconnected_callback: Callable[[Any], None] | None = None,
        **kwargs: Any,
    ) -> FakeBleakClient:
        """Create and connect a fake client."""
        if self.fail_next is not None:
            error, self.fail_next = self.fail_next, None
            raise error
        client = FakeBleakClient(device, disconnected_callback, **self.client_kwargs)
        await client.connect()
        self.clients.append(client)
        return client
