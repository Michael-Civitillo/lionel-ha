"""A fake bleak client used to exercise the LionChief client without hardware.

``FakeConnector`` replaces ``bleak_retry_connector.establish_connection`` and
hands out ``FakeBleakClient`` objects. Both have switches to simulate the
things that go wrong with real radios: connections that fail or hang, writes
that fail, hang or drop the link, reads that fail, and so on.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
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
    SERVICE_UUID,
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

# What a locomotive answers to the two state queries (query opcode -> frame):
# reverse, headlight on, bell off; horn 14/-2, bell 2/0, speech 2/1, engine 6/0.
DEFAULT_ANSWERS: dict[int, bytes] = {
    0x01: bytes.fromhex("0081020002030C04"),
    0x04: bytes.fromhex("0084000EFE020002010600"),
}


@dataclass(frozen=True)
class FakeCharacteristic:
    """Just enough of a GATT characteristic for the client."""

    uuid: str
    properties: tuple[str, ...] = ("read",)


@dataclass(frozen=True)
class FakeService:
    """Just enough of a GATT service for the client."""

    uuid: str
    characteristics: tuple[FakeCharacteristic, ...] = ()


class FakeServices:
    """Minimal stand-in for ``BleakGATTServiceCollection``."""

    def __init__(self, services: list[FakeService]) -> None:
        """Initialise with the services that exist."""
        self._services = services

    def __iter__(self) -> Iterator[FakeService]:
        """Iterate over the services."""
        return iter(self._services)

    def get_characteristic(self, specifier: Any) -> FakeCharacteristic | None:
        """Look a characteristic up by UUID."""
        wanted = str(specifier).lower()
        for service in self._services:
            for characteristic in service.characteristics:
                if characteristic.uuid == wanted:
                    return characteristic
        return None

    def get_service(self, specifier: Any) -> FakeService | None:
        """Look a service up by UUID."""
        wanted = str(specifier).lower()
        return next((service for service in self._services if service.uuid == wanted), None)


@dataclass
class FakeBleakClient:
    """Fake bleak client recording writes and simulating notifications."""

    ble_device: Any
    disconnected_callback: Callable[[Any], None] | None = None
    # What the device looks like.
    has_command_char: bool = True
    has_status_char: bool = True
    has_device_info: bool = True
    identity: dict[str, bytes] = field(default_factory=lambda: dict(DEFAULT_IDENTITY))
    # Answer state queries like a locomotive would (None = stay silent).
    answers: dict[int, bytes] | None = None
    # Failure switches.
    fail_writes: bool = False  # every write fails, the link stays up
    write_errors: list[BaseException] = field(default_factory=list)  # one per write, in order
    drop_on_write: bool = False  # the link drops when something is written
    write_gate: asyncio.Event | None = None  # writes wait until this is set
    read_gate: asyncio.Event | None = None  # reads wait until this is set
    notify_error: BaseException | None = None  # start_notify fails
    notify_gate: asyncio.Event | None = None  # start_notify waits until this is set
    drop_on_notify: bool = False  # the link drops while subscribing
    disconnect_gate: asyncio.Event | None = None  # disconnect waits until this is set
    disconnect_error: BaseException | None = None
    # Records.
    writes: list[bytes] = field(default_factory=list)
    write_responses: list[bool | None] = field(default_factory=list)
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
        lionchief = []
        if self.has_command_char:
            lionchief.append(FakeCharacteristic(COMMAND_CHAR_UUID, ("write",)))
        if self.has_status_char:
            lionchief.append(FakeCharacteristic(STATUS_CHAR_UUID, ("notify",)))
        services = [FakeService(SERVICE_UUID, tuple(lionchief))]
        if self.has_device_info:
            services.append(
                FakeService(
                    DEVICE_INFORMATION_SERVICE_UUID,
                    tuple(FakeCharacteristic(uuid) for uuid in self.identity),
                )
            )
        return FakeServices(services)

    async def connect(self, **kwargs: Any) -> bool:
        """Connect."""
        self._connected = True
        return True

    async def disconnect(self) -> bool:
        """Disconnect and fire the disconnect callback like BlueZ does."""
        self.disconnect_calls += 1
        if self.disconnect_gate is not None:
            await self.disconnect_gate.wait()
        if self.disconnect_error is not None:
            raise self.disconnect_error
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
        """Record a write, or fail the way the switches say."""
        if not self._connected:
            raise BleakError("not connected")
        if self.write_gate is not None:
            await self.write_gate.wait()
        if self.drop_on_write:
            self.drop_on_write = False
            self.simulate_disconnect()
            raise BleakError("link lost while writing")
        if self.write_errors:
            raise self.write_errors.pop(0)
        if self.fail_writes:
            raise BleakError("write failed")
        self.writes.append(bytes(data))
        self.write_responses.append(response)
        if self.answers is not None and len(data) > 1 and data[1] in self.answers:
            # The answer arrives a little later, like a real notification.
            asyncio.get_running_loop().call_soon(self._answer, self.answers[data[1]])

    def _answer(self, frame: bytes) -> None:
        if self._connected and self.notify_handler is not None:
            self.simulate_notification(frame)

    async def read_gatt_char(self, char: Any) -> bytearray:
        """Return the identity value for a characteristic."""
        if not self._connected:
            raise BleakError("not connected")
        if self.read_gate is not None:
            await self.read_gate.wait()
        uuid = char.uuid
        self.reads.append(uuid)
        value = self.identity.get(uuid)
        if value is None:
            raise BleakError("read failed")
        return bytearray(value)

    async def start_notify(self, char: Any, handler: Callable[[Any, bytearray], None]) -> None:
        """Register the notification handler."""
        if self.notify_gate is not None:
            await self.notify_gate.wait()
        if self.drop_on_notify:
            self.simulate_disconnect()
            raise BleakError("link lost while subscribing")
        if self.notify_error is not None:
            raise self.notify_error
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
        # Applied to every new client.
        self.client_kwargs = client_kwargs
        # Applied to one new client each, in order, on top of ``client_kwargs``.
        self.next_client_kwargs: list[dict[str, Any]] = []
        self.clients: list[FakeBleakClient] = []
        # Errors raised by the next calls, in order, instead of connecting.
        self.failures: list[BaseException] = []
        # Connecting waits until this is set.
        self.gate: asyncio.Event | None = None
        self.calls = 0
        self.client_classes: list[Any] = []

    @property
    def client(self) -> FakeBleakClient:
        """Return the most recently created client."""
        return self.clients[-1]

    @property
    def fail_next(self) -> BaseException | None:
        """Return the error the next call raises, if any."""
        return self.failures[0] if self.failures else None

    @fail_next.setter
    def fail_next(self, error: BaseException) -> None:
        self.failures.append(error)

    async def __call__(
        self,
        client_class: Any,
        device: Any,
        name: str,
        disconnected_callback: Callable[[Any], None] | None = None,
        **kwargs: Any,
    ) -> FakeBleakClient:
        """Create and connect a fake client."""
        self.calls += 1
        self.client_classes.append(client_class)
        if self.gate is not None:
            await self.gate.wait()
        if self.failures:
            raise self.failures.pop(0)
        client_kwargs = dict(self.client_kwargs)
        if self.next_client_kwargs:
            client_kwargs.update(self.next_client_kwargs.pop(0))
        client = FakeBleakClient(device, disconnected_callback, **client_kwargs)
        await client.connect()
        self.clients.append(client)
        return client
