"""Asyncio client for a Lionel LionChief locomotive.

This module has no Home Assistant dependencies. It is used by the integration
(through ``coordinator.py`` and the entities) and by ``scripts/lionchief_cli.py``.

How a command travels::

    client.set_speed(12)
      -> _send(frame)                 re-enables automatic connection management
        -> _operation_lock            one write at a time
          -> _send_locked(frame)      retried up to DEFAULT_ATTEMPTS times
            -> _ensure_connected()    connects if needed, resets the idle timer
            -> _write(frame)          bleak write_gatt_char
      -> state updated optimistically, state callbacks fired

Connection lifecycle (the pattern used by Home Assistant's own BLE libraries):

* **Connect on demand.** The first command opens the connection, resolves the
  characteristics, subscribes to status notifications and reads the Device
  Information service once.
* **Idle release.** ``idle_timeout`` seconds after the last command the link is
  closed so the hand-held remote or the Lionel app can take over. The timer
  never fires while the locomotive is moving, because a LionChief locomotive
  stops as soon as its controller disappears.
* **Always connected.** With ``always_connected=True`` the link is kept open and
  re-established whenever the locomotive is seen again.
* **Unexpected drops.** The state is marked stopped (the train stops by itself),
  one reconnect is attempted, and the previous speed is re-sent only when
  ``resume_speed`` is on.

Adding a command: add the frame builder in ``protocol.py`` and the registry
entry in ``commands.py``, then add one ``set_*`` method in the *Commands*
section below that sends the frame, updates ``self._state`` and calls
``self._fire_state_callbacks()``. See ``docs/architecture.md`` for the full
recipe.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable, Coroutine
import logging
from typing import Any

from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bleak.backends.service import BleakGATTServiceCollection
from bleak.exc import BleakDBusError
from bleak_retry_connector import (
    BLEAK_RETRY_EXCEPTIONS,
    BleakClientWithServiceCache,
    establish_connection,
    retry_bluetooth_connection_error,
)

from .const import (
    CHAR_FIRMWARE_REVISION_UUID,
    CHAR_HARDWARE_REVISION_UUID,
    CHAR_MANUFACTURER_NAME_UUID,
    CHAR_MODEL_NUMBER_UUID,
    CHAR_SERIAL_NUMBER_UUID,
    CHAR_SOFTWARE_REVISION_UUID,
    COMMAND_CHAR_UUID,
    DEFAULT_HORN_PULSE,
    DEFAULT_IDLE_TIMEOUT,
    DEFAULT_PITCH_VOLUME,
    DEVICE_INFORMATION_SERVICE_UUID,
    FRAME_HISTORY_SIZE,
    STATUS_CHAR_UUID,
)
from .exceptions import (
    CharacteristicMissingError,
    ClientStoppedError,
    LionChiefError,
    NotConnectedError,
)
from .models import (
    DeviceIdentity,
    Direction,
    SoundChannel,
    StatusUpdate,
    TrainState,
    UnknownFrame,
)
from .protocol import (
    announce_frame,
    bell_frame,
    build_frame,
    direction_frame,
    disconnect_frame,
    frame_to_hex,
    horn_frame,
    lights_frame,
    master_volume_frame,
    parse_notification,
    smoke_frame,
    sound_pitch_frame,
    sound_volume_frame,
    speed_frame,
)

_LOGGER = logging.getLogger(__name__)

DEFAULT_ATTEMPTS = 3
BLEAK_BACKOFF_TIME = 0.25
RECONNECT_DELAY = 1.0
RECONNECT_MAX_DELAY = 30.0
RECONNECT_ATTEMPTS_ON_DEMAND = 1
RECONNECT_ATTEMPTS_ALWAYS_CONNECTED = 6
IDENTITY_READ_TIMEOUT = 10.0

StateCallback = Callable[[TrainState], None]
FrameCallback = Callable[[bytes, StatusUpdate | UnknownFrame], None]
IdentityCallback = Callable[[DeviceIdentity], None]

_IDENTITY_CHARACTERISTICS: dict[str, str] = {
    "model_number": CHAR_MODEL_NUMBER_UUID,
    "serial_number": CHAR_SERIAL_NUMBER_UUID,
    "firmware_revision": CHAR_FIRMWARE_REVISION_UUID,
    "hardware_revision": CHAR_HARDWARE_REVISION_UUID,
    "software_revision": CHAR_SOFTWARE_REVISION_UUID,
    "manufacturer_name": CHAR_MANUFACTURER_NAME_UUID,
}

_CONNECTION_ERRORS = (*BLEAK_RETRY_EXCEPTIONS, LionChiefError)


def _decode_string(data: bytes | bytearray) -> str | None:
    text = bytes(data).split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()
    return text or None


class LionChiefClient:
    """Control one LionChief locomotive over BLE.

    Typical use::

        client = LionChiefClient(ble_device, advertisement_data, idle_timeout=120)
        unsubscribe = client.register_callback(lambda state: print(state.speed))
        await client.set_speed(10)      # connects, writes, updates state
        await client.stop()             # on shutdown

    Internal flags (read them before touching connection code):

    ``_expected_disconnect``
        True while *we* are closing the link, so the bleak disconnect callback
        does not treat it as a failure.
    ``_user_disconnected``
        Set by :meth:`disconnect` (the Disconnect button). Suspends automatic
        reconnects until the next command.
    ``_stopped``
        Set by :meth:`stop`. The client can no longer be used.

    Locks: ``_connect_lock`` guards connect/disconnect, ``_operation_lock``
    serialises writes so frames never interleave.
    """

    def __init__(
        self,
        ble_device: BLEDevice,
        advertisement_data: AdvertisementData | None = None,
        *,
        idle_timeout: float | None = DEFAULT_IDLE_TIMEOUT,
        always_connected: bool = False,
        resume_speed: bool = False,
        identity: DeviceIdentity | None = None,
    ) -> None:
        """Initialise the client.

        ``idle_timeout`` seconds after the last command (and only while the
        locomotive is stopped) the connection is released. ``None`` or ``0``
        disables the idle release. ``always_connected`` keeps the link up and
        reconnects whenever the locomotive is seen. ``resume_speed`` re-sends
        the last speed after an unexpected disconnect while moving.
        """
        self._ble_device = ble_device
        self._advertisement_data = advertisement_data
        self._idle_timeout = idle_timeout if idle_timeout and idle_timeout > 0 else None
        self._always_connected = always_connected
        self._resume_speed = resume_speed
        self._identity = identity
        self._state = TrainState()
        if advertisement_data is not None:
            self._state.rssi = advertisement_data.rssi
        self._client: BleakClientWithServiceCache | None = None
        self._command_char: BleakGATTCharacteristic | None = None
        self._status_char: BleakGATTCharacteristic | None = None
        self._connect_lock = asyncio.Lock()
        self._operation_lock = asyncio.Lock()
        self._disconnect_timer: asyncio.TimerHandle | None = None
        self._expected_disconnect = False
        self._user_disconnected = False
        self._stopped = False
        self._state_callbacks: list[StateCallback] = []
        self._frame_callbacks: list[FrameCallback] = []
        self._identity_callbacks: list[IdentityCallback] = []
        self._frames: deque[bytes] = deque(maxlen=FRAME_HISTORY_SIZE)
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._reconnect_task: asyncio.Task[None] | None = None

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------
    @property
    def address(self) -> str:
        """Return the Bluetooth address of the locomotive."""
        return self._ble_device.address

    @property
    def name(self) -> str:
        """Return the advertised name, falling back to the address."""
        return self._ble_device.name or self._ble_device.address

    @property
    def state(self) -> TrainState:
        """Return the last known state."""
        return self._state

    @property
    def identity(self) -> DeviceIdentity | None:
        """Return the Device Information strings, once read."""
        return self._identity

    @property
    def rssi(self) -> int | None:
        """Return the last advertised RSSI."""
        return self._state.rssi

    @property
    def is_connected(self) -> bool:
        """Return True while a GATT connection is open."""
        return self._client is not None and self._client.is_connected

    @property
    def always_connected(self) -> bool:
        """Return True when the client keeps the connection alive."""
        return self._always_connected

    @property
    def user_disconnected(self) -> bool:
        """Return True after an explicit disconnect until the next command."""
        return self._user_disconnected

    @property
    def frames(self) -> tuple[bytes, ...]:
        """Return the most recent raw notification frames."""
        return tuple(self._frames)

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------
    def set_ble_device_and_advertisement_data(
        self, ble_device: BLEDevice, advertisement_data: AdvertisementData | None
    ) -> None:
        """Update the device object and RSSI from a fresh advertisement."""
        self._ble_device = ble_device
        self._advertisement_data = advertisement_data
        if advertisement_data is not None and advertisement_data.rssi != self._state.rssi:
            self._state.rssi = advertisement_data.rssi
            self._fire_state_callbacks()

    def register_callback(self, callback: StateCallback) -> Callable[[], None]:
        """Register a callback fired on every state change."""
        self._state_callbacks.append(callback)

        def _unregister() -> None:
            if callback in self._state_callbacks:
                self._state_callbacks.remove(callback)

        return _unregister

    def register_frame_callback(self, callback: FrameCallback) -> Callable[[], None]:
        """Register a callback fired for every notification frame."""
        self._frame_callbacks.append(callback)

        def _unregister() -> None:
            if callback in self._frame_callbacks:
                self._frame_callbacks.remove(callback)

        return _unregister

    def register_identity_callback(self, callback: IdentityCallback) -> Callable[[], None]:
        """Register a callback fired when the device identity has been read."""
        self._identity_callbacks.append(callback)

        def _unregister() -> None:
            if callback in self._identity_callbacks:
                self._identity_callbacks.remove(callback)

        return _unregister

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------
    async def connect(self) -> None:
        """Open the connection without sending a command."""
        self._user_disconnected = False
        await self._ensure_connected()

    async def disconnect(self, *, notify_train: bool = True) -> None:
        """Release the locomotive so a remote or the app can take over.

        Automatic reconnection stays suspended until the next command.
        """
        self._user_disconnected = True
        self._cancel_reconnect()
        await self._execute_disconnect(notify_train=notify_train)

    async def stop(self) -> None:
        """Shut the client down for good."""
        self._stopped = True
        self._cancel_reconnect()
        self._cancel_disconnect_timer()
        await self._execute_disconnect(notify_train=True)
        for task in list(self._background_tasks):
            task.cancel()

    def async_request_connect(self) -> None:
        """Ask for a background connection (used when the locomotive is seen again)."""
        if (
            not self._always_connected
            or self._stopped
            or self._user_disconnected
            or self.is_connected
        ):
            return
        self._schedule_reconnect(previous_speed=0, attempts=RECONNECT_ATTEMPTS_ON_DEMAND)

    # ------------------------------------------------------------------
    # Commands
    #
    # One method per command. Each one: build the frame with a helper from
    # protocol.py, send it, record the new value in self._state (the
    # locomotive rarely reports state, so this is optimistic) and fire the
    # callbacks so entities update. Keep this pattern when adding commands.
    # ------------------------------------------------------------------
    async def set_speed(self, speed: int) -> None:
        """Set the speed (0 stops)."""
        await self._send(speed_frame(speed))
        self._state.speed = int(speed)
        self._fire_state_callbacks()

    async def stop_train(self) -> None:
        """Stop the locomotive."""
        await self.set_speed(0)

    async def set_direction(self, direction: Direction | int) -> None:
        """Set the travel direction."""
        direction = Direction(direction)
        await self._send(direction_frame(direction))
        self._state.direction = direction
        self._fire_state_callbacks()

    async def set_bell(self, on: bool) -> None:
        """Ring or silence the bell."""
        await self._send(bell_frame(on))
        self._state.bell = bool(on)
        self._fire_state_callbacks()

    async def set_horn(self, on: bool) -> None:
        """Start or stop the horn/whistle."""
        await self._send(horn_frame(on))
        self._state.horn = bool(on)
        self._fire_state_callbacks()

    async def horn_pulse(self, duration: float = DEFAULT_HORN_PULSE) -> None:
        """Sound the horn for ``duration`` seconds."""
        await self.set_horn(True)
        try:
            await asyncio.sleep(duration)
        finally:
            await self.set_horn(False)

    async def set_lights(self, on: bool) -> None:
        """Turn the headlight on or off."""
        await self._send(lights_frame(on))
        self._state.lights = bool(on)
        self._fire_state_callbacks()

    async def set_smoke(self, on: bool) -> None:
        """Turn the smoke unit on or off (experimental command)."""
        await self._send(smoke_frame(on))
        self._state.smoke = bool(on)
        self._fire_state_callbacks()

    async def announce(self, index: int = 0) -> None:
        """Play announcement ``index`` (0 = random)."""
        await self._send(announce_frame(index))

    async def set_master_volume(self, volume: int) -> None:
        """Set the master volume (0-7)."""
        await self._send(master_volume_frame(volume))
        self._state.master_volume = int(volume)
        self._fire_state_callbacks()

    async def set_sound_volume(self, channel: SoundChannel | int, volume: int) -> None:
        """Set the volume (0-15) of one sound channel."""
        channel = SoundChannel(channel)
        await self._send(sound_volume_frame(channel, volume))
        self._state.sound_volumes[channel] = int(volume)
        self._fire_state_callbacks()

    async def set_sound_pitch(self, channel: SoundChannel | int, pitch: int) -> None:
        """Set the pitch (-2..2) of one sound channel."""
        channel = SoundChannel(channel)
        volume = self._state.sound_volumes.get(channel, DEFAULT_PITCH_VOLUME)
        await self._send(sound_pitch_frame(channel, pitch, volume))
        self._state.sound_pitches[channel] = int(pitch)
        self._fire_state_callbacks()

    async def send_raw(self, opcode: int, *arguments: int) -> bytes:
        """Send an arbitrary command and return the frame that was written."""
        frame = build_frame(opcode, *arguments)
        await self._send(frame)
        return frame

    async def send_frame(self, frame: bytes) -> None:
        """Send a pre-built frame as-is."""
        if len(frame) < 3:
            raise ValueError("a frame needs at least header, opcode and checksum")
        await self._send(bytes(frame))

    # ------------------------------------------------------------------
    # Internals: sending
    #
    # _send -> _send_locked (retried) -> _ensure_connected + _write.
    # Failures close the connection so the retry starts from a clean link.
    # ------------------------------------------------------------------
    async def _send(self, frame: bytes) -> None:
        # Any command re-enables automatic connection management.
        self._user_disconnected = False
        if self._operation_lock.locked():
            _LOGGER.debug("%s: Waiting for previous command to finish", self.name)
        async with self._operation_lock:
            await self._send_locked(frame)

    @retry_bluetooth_connection_error(DEFAULT_ATTEMPTS)
    async def _send_locked(self, frame: bytes) -> None:
        try:
            await self._ensure_connected()
            await self._write(frame)
        except BleakDBusError as err:
            _LOGGER.debug(
                "%s: DBus error sending %s, backing off %ss: %s",
                self.name,
                frame_to_hex(frame),
                BLEAK_BACKOFF_TIME,
                err,
            )
            await asyncio.sleep(BLEAK_BACKOFF_TIME)
            await self._execute_disconnect(notify_train=False)
            raise
        except BLEAK_RETRY_EXCEPTIONS as err:
            _LOGGER.debug("%s: Error sending %s: %s", self.name, frame_to_hex(frame), err)
            await self._execute_disconnect(notify_train=False)
            raise

    async def _write(self, frame: bytes) -> None:
        client = self._client
        char = self._command_char
        if client is None or char is None or not client.is_connected:
            raise NotConnectedError(f"{self.name} is not connected")
        _LOGGER.debug("%s: TX %s", self.name, frame_to_hex(frame))
        await client.write_gatt_char(char, frame)

    # ------------------------------------------------------------------
    # Internals: connecting
    # ------------------------------------------------------------------
    async def _ensure_connected(self) -> None:
        if self._stopped:
            raise ClientStoppedError(f"{self.name}: client has been stopped")
        if self._connect_lock.locked():
            _LOGGER.debug("%s: Waiting for connection to complete", self.name)
        if self.is_connected:
            self._reset_disconnect_timer()
            return
        async with self._connect_lock:
            if self.is_connected:
                self._reset_disconnect_timer()
                return
            _LOGGER.debug("%s: Connecting (RSSI %s)", self.name, self.rssi)
            client = await self._connect_and_resolve()
            self._client = client
            self._expected_disconnect = False
            self._reset_disconnect_timer()
            if self._status_char is not None:
                try:
                    await client.start_notify(self._status_char, self._notification_handler)
                except BLEAK_RETRY_EXCEPTIONS as err:
                    # Status notifications are useful but not required.
                    _LOGGER.debug("%s: Could not subscribe to status frames: %s", self.name, err)
            _LOGGER.debug("%s: Connected", self.name)
            self._set_connected(True)
            if self._identity is None:
                await self._read_identity(client)

    async def _connect_and_resolve(self) -> BleakClientWithServiceCache:
        """Connect and resolve the characteristics, clearing a stale cache once."""
        for attempt in range(2):
            client = await establish_connection(
                BleakClientWithServiceCache,
                self._ble_device,
                self.name,
                self._disconnected,
                use_services_cache=True,
                ble_device_callback=lambda: self._ble_device,
            )
            try:
                self._resolve_characteristics(client.services)
            except CharacteristicMissingError:
                if attempt == 0:
                    _LOGGER.debug(
                        "%s: Command characteristic missing, clearing cache and retrying",
                        self.name,
                    )
                    self._expected_disconnect = True
                    await client.clear_cache()
                    await client.disconnect()
                    continue
                self._expected_disconnect = True
                await client.disconnect()
                raise
            return client
        raise CharacteristicMissingError(self.name)  # pragma: no cover - loop always returns

    def _resolve_characteristics(self, services: BleakGATTServiceCollection) -> None:
        command_char = services.get_characteristic(COMMAND_CHAR_UUID)
        if command_char is None:
            raise CharacteristicMissingError(
                f"{self.name}: command characteristic {COMMAND_CHAR_UUID} not found"
            )
        self._command_char = command_char
        self._status_char = services.get_characteristic(STATUS_CHAR_UUID)
        if self._status_char is None:
            _LOGGER.debug("%s: No status characteristic, state will be optimistic", self.name)

    async def _read_identity(self, client: BleakClientWithServiceCache) -> None:
        """Read the Device Information service once."""
        services = client.services
        if services.get_service(DEVICE_INFORMATION_SERVICE_UUID) is None:
            _LOGGER.debug("%s: No Device Information service", self.name)
            self._set_identity(DeviceIdentity())
            return
        values: dict[str, str | None] = {}
        complete = True
        try:
            async with asyncio.timeout(IDENTITY_READ_TIMEOUT):
                for field_name, uuid in _IDENTITY_CHARACTERISTICS.items():
                    char = services.get_characteristic(uuid)
                    if char is None:
                        continue
                    try:
                        values[field_name] = _decode_string(await client.read_gatt_char(char))
                    except BLEAK_RETRY_EXCEPTIONS as err:
                        complete = False
                        _LOGGER.debug("%s: Could not read %s: %s", self.name, field_name, err)
        except TimeoutError:
            complete = False
            _LOGGER.debug("%s: Timed out reading Device Information", self.name)
        identity = DeviceIdentity(**values)
        if identity.is_empty and not complete:
            # Nothing useful was read; try again on the next connection.
            return
        self._set_identity(identity)

    def _set_identity(self, identity: DeviceIdentity) -> None:
        self._identity = identity
        _LOGGER.debug("%s: Device identity %s", self.name, identity)
        for callback in list(self._identity_callbacks):
            try:
                callback(identity)
            except Exception:
                _LOGGER.exception("%s: Error in identity callback", self.name)

    # ------------------------------------------------------------------
    # Internals: disconnecting
    #
    # The idle timer is (re)armed by every command. When it fires we release
    # the locomotive, unless it is moving, in which case we re-arm and keep
    # the link. _execute_disconnect is the single place that closes a
    # connection; _disconnected handles bleak telling us the link dropped.
    # ------------------------------------------------------------------
    def _reset_disconnect_timer(self) -> None:
        self._cancel_disconnect_timer()
        self._expected_disconnect = False
        if self._always_connected or self._idle_timeout is None:
            return
        loop = asyncio.get_running_loop()
        self._disconnect_timer = loop.call_later(self._idle_timeout, self._idle_timeout_fired)

    def _cancel_disconnect_timer(self) -> None:
        if self._disconnect_timer is not None:
            self._disconnect_timer.cancel()
            self._disconnect_timer = None

    def _idle_timeout_fired(self) -> None:
        self._disconnect_timer = None
        if self._state.moving:
            # Never release the locomotive while it is moving: it would stop.
            _LOGGER.debug("%s: Idle timeout while moving, staying connected", self.name)
            loop = asyncio.get_running_loop()
            self._disconnect_timer = loop.call_later(
                self._idle_timeout or DEFAULT_IDLE_TIMEOUT, self._idle_timeout_fired
            )
            return
        _LOGGER.debug(
            "%s: Releasing connection after %s seconds idle", self.name, self._idle_timeout
        )
        self._create_background_task(self._execute_disconnect(notify_train=True))

    async def _execute_disconnect(self, *, notify_train: bool) -> None:
        async with self._connect_lock:
            self._cancel_disconnect_timer()
            client = self._client
            command_char = self._command_char
            status_char = self._status_char
            self._expected_disconnect = True
            self._client = None
            self._command_char = None
            self._status_char = None
            if client is not None and client.is_connected:
                if notify_train and command_char is not None:
                    try:
                        _LOGGER.debug("%s: TX %s", self.name, frame_to_hex(disconnect_frame()))
                        await client.write_gatt_char(command_char, disconnect_frame())
                    except BLEAK_RETRY_EXCEPTIONS as err:
                        _LOGGER.debug("%s: Could not send disconnect notice: %s", self.name, err)
                if status_char is not None:
                    try:
                        await client.stop_notify(status_char)
                    except BLEAK_RETRY_EXCEPTIONS as err:
                        _LOGGER.debug("%s: Could not stop notifications: %s", self.name, err)
                try:
                    await client.disconnect()
                except BLEAK_RETRY_EXCEPTIONS as err:
                    _LOGGER.debug("%s: Error disconnecting: %s", self.name, err)
            self._set_connected(False)

    def _disconnected(self, client: BleakClientWithServiceCache) -> None:
        """Handle the bleak disconnect callback."""
        if client is not self._client:
            # A connection we already gave up on (replaced, released or stale).
            _LOGGER.debug("%s: Disconnect callback for a superseded connection", self.name)
            return
        if self._expected_disconnect:
            _LOGGER.debug("%s: Disconnected", self.name)
            return
        previous_speed = self._state.speed
        if previous_speed:
            _LOGGER.warning(
                "%s: Unexpectedly disconnected while moving; the locomotive stops on its own",
                self.name,
            )
        else:
            _LOGGER.warning("%s: Unexpectedly disconnected", self.name)
        self._cancel_disconnect_timer()
        self._client = None
        self._command_char = None
        self._status_char = None
        # A LionChief locomotive stops (and silences the horn) when its controller disappears.
        self._state.speed = 0
        if self._state.horn:
            self._state.horn = False
        self._set_connected(False, force_callbacks=True)
        if self._stopped or self._user_disconnected:
            return
        if self._always_connected:
            self._schedule_reconnect(previous_speed, RECONNECT_ATTEMPTS_ALWAYS_CONNECTED)
        elif previous_speed:
            self._schedule_reconnect(previous_speed, RECONNECT_ATTEMPTS_ON_DEMAND)

    # ------------------------------------------------------------------
    # Internals: reconnecting
    #
    # Only one reconnect task runs at a time. Attempts back off exponentially
    # and stop as soon as the user disconnects, the client is stopped, or a
    # connection exists.
    # ------------------------------------------------------------------
    def _schedule_reconnect(self, previous_speed: int, attempts: int) -> None:
        if self._reconnect_task is not None and not self._reconnect_task.done():
            return
        self._reconnect_task = self._create_background_task(
            self._reconnect(previous_speed, attempts)
        )

    def _cancel_reconnect(self) -> None:
        if self._reconnect_task is not None and not self._reconnect_task.done():
            self._reconnect_task.cancel()
        self._reconnect_task = None

    async def _reconnect(self, previous_speed: int, attempts: int) -> None:
        delay = RECONNECT_DELAY
        for attempt in range(1, attempts + 1):
            await asyncio.sleep(delay)
            if self._stopped or self._user_disconnected or self.is_connected:
                return
            try:
                await self._ensure_connected()
            except _CONNECTION_ERRORS as err:
                _LOGGER.debug(
                    "%s: Reconnect attempt %s/%s failed: %s", self.name, attempt, attempts, err
                )
                delay = min(delay * 2, RECONNECT_MAX_DELAY)
                continue
            _LOGGER.info("%s: Reconnected", self.name)
            if previous_speed and self._resume_speed:
                _LOGGER.info("%s: Resuming speed %s", self.name, previous_speed)
                try:
                    await self.set_speed(previous_speed)
                except _CONNECTION_ERRORS as err:
                    _LOGGER.debug("%s: Could not resume speed: %s", self.name, err)
            return
        _LOGGER.debug("%s: Giving up reconnecting after %s attempts", self.name, attempts)

    # ------------------------------------------------------------------
    # Internals: notifications and callbacks
    #
    # Every notification frame is kept in a small ring buffer for diagnostics
    # and handed to the frame callbacks. Known frames (see protocol.py) also
    # update the state so entities follow what the locomotive reports.
    # ------------------------------------------------------------------
    def _notification_handler(self, _sender: BleakGATTCharacteristic, data: bytearray) -> None:
        raw = bytes(data)
        _LOGGER.debug("%s: RX %s", self.name, frame_to_hex(raw))
        self._frames.append(raw)
        parsed = parse_notification(raw)
        self._state.last_frame = raw
        if isinstance(parsed, StatusUpdate):
            self._state.last_status = parsed
            self._state.speed = parsed.speed
            self._state.direction = parsed.direction
            self._state.lights = parsed.lights
            self._state.bell = parsed.bell
        self._fire_state_callbacks()
        for callback in list(self._frame_callbacks):
            try:
                callback(raw, parsed)
            except Exception:
                _LOGGER.exception("%s: Error in frame callback", self.name)

    def _set_connected(self, connected: bool, *, force_callbacks: bool = False) -> None:
        if self._state.connected != connected or force_callbacks:
            self._state.connected = connected
            self._fire_state_callbacks()

    def _fire_state_callbacks(self) -> None:
        for callback in list(self._state_callbacks):
            try:
                callback(self._state)
            except Exception:
                _LOGGER.exception("%s: Error in state callback", self.name)

    def _create_background_task(self, coro: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.get_running_loop().create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task
