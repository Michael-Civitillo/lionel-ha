"""Asyncio client for a Lionel LionChief locomotive.

This module has no Home Assistant dependencies. It is used by the integration
(through ``coordinator.py`` and the entities) and by ``scripts/lionchief_cli.py``.

How a command travels::

    client.set_speed(12)
      -> _send(frame, then=commit)    re-enables automatic connection management
        -> _operation_lock            one GATT operation at a time
          -> _run_locked(frame)       up to DEFAULT_ATTEMPTS tries
            -> _ensure_connected()    connects if needed
            -> _write(frame)          bleak write_gatt_char
          -> _commit(speed=12)        state updated optimistically, callbacks fired

Connection lifecycle (the pattern used by Home Assistant's own BLE libraries):

* **Connect on demand.** The first command opens the connection and resolves
  the characteristics. Housekeeping that is not needed to deliver the command
  (asking the locomotive for its state, reading the Device Information
  service) runs afterwards in the background, so it never delays a command.
* **Idle release.** ``idle_timeout`` seconds after the last command the link is
  closed so the hand-held remote or the Lionel app can take over. The timer
  never fires while the locomotive is moving, because a LionChief locomotive
  stops as soon as its controller disappears.
* **Always connected.** With ``always_connected=True`` the link is kept open and
  re-established whenever the locomotive is seen again.
* **Lost links.** Whenever the link ends, deliberately or not, the state is
  marked stopped (the train stops by itself). After an unexpected drop one
  reconnect is attempted, and the previous speed is re-sent only when
  ``resume_speed`` is on.
* **Failed writes.** A write that fails while the link is still up is retried
  on the same link: tearing the connection down would stop a moving train for
  no reason. The link is only dropped when it is gone or stays silent.

State: the locomotive only reports its state when asked. Commands update
``TrainState`` optimistically through :meth:`LionChiefClient._commit`. With
``sync_state`` the client asks after connecting and fills in what the
locomotive remembers (direction, headlight, bell, volumes, pitches). An answer
never overrides a value that was commanded after the question was asked, and
the reported speed is never taken over (see :meth:`LionChiefClient._adopt_status`).

Adding a command: add the frame builder in ``protocol.py`` and the registry
entry in ``commands.py``, then add one ``set_*`` method in the *Commands*
section below that sends the frame with ``then=lambda: self._commit(<field>=
<value>)``. See ``docs/architecture.md`` for the full recipe.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine, Hashable
import contextlib
import logging
from typing import TYPE_CHECKING, Any

from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bleak.backends.service import BleakGATTServiceCollection
from bleak.exc import BleakError
import bleak_retry_connector
from bleak_retry_connector import (
    BLEAK_RETRY_EXCEPTIONS,
    BleakAbortedError,
    BleakConnectionError,
    BleakNotFoundError,
    BleakOutOfConnectionSlotsError,
    establish_connection,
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
    SoundSettings,
    StatusUpdate,
    TrainState,
    WriteMode,
)
from .protocol import (
    SOUND_SETTINGS_OPCODE,
    STATUS_OPCODE,
    ChecksumMode,
    ParsedFrame,
    announce_frame,
    apply_checksum_mode,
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
    sound_settings_query_frame,
    sound_volume_frame,
    speed_frame,
    status_query_frame,
)

if TYPE_CHECKING:
    from bleak_retry_connector import BleakClientWithServiceCache

_LOGGER = logging.getLogger(__name__)

# Tries per command (connecting and writing together count as one try).
DEFAULT_ATTEMPTS = 3
# Pause between tries of one command.
RETRY_BACKOFF = 0.25
# A write that takes longer than this is treated as failed. Writes normally
# finish within a fraction of a second, also through a Bluetooth proxy.
WRITE_TIMEOUT = 5.0
# Background reconnect after an unexpected drop: first delay, cap and tries.
RECONNECT_DELAY = 1.0
RECONNECT_MAX_DELAY = 30.0
RECONNECT_ATTEMPTS_ON_DEMAND = 1
RECONNECT_ATTEMPTS_ALWAYS_CONNECTED = 6
# After failed background connects, connect requests are ignored for a while.
CONNECT_REQUEST_BACKOFF = 5.0
CONNECT_REQUEST_MAX_BACKOFF = 300.0
# Reading the Device Information service: per read, and connections to try.
IDENTITY_READ_TIMEOUT = 3.0
MAX_IDENTITY_ATTEMPTS = 3
# Closing a connection: per step, and in total when the client is stopped.
TEARDOWN_STEP_TIMEOUT = 5.0
STOP_TIMEOUT = 10.0

# A frame, or a function that builds it once the operation lock is held (for
# frames that depend on the state left behind by the command before them).
FrameSource = bytes | Callable[[], bytes]
StateCallback = Callable[[TrainState], None]
FrameCallback = Callable[[bytes, ParsedFrame], None]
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

# Raised by establish_connection after it has used up its own retries. Trying
# again straight away only delays the error message, so these are not retried.
_CONNECT_GAVE_UP = (
    BleakNotFoundError,
    BleakOutOfConnectionSlotsError,
    BleakAbortedError,
    BleakConnectionError,
)


def _decode_string(data: bytes | bytearray) -> str | None:
    text = bytes(data).split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()
    return text or None


def describe_gatt(services: Any) -> list[dict[str, Any]]:
    """Return a JSON friendly description of a GATT table.

    Kept for diagnostics so that owners of locomotives this library does not
    know yet can report which services and characteristics theirs exposes.
    """
    table: list[dict[str, Any]] = []
    try:
        for service in services:
            table.append(
                {
                    "uuid": str(service.uuid),
                    "characteristics": [
                        {"uuid": str(char.uuid), "properties": sorted(char.properties)}
                        for char in service.characteristics
                    ],
                }
            )
    except Exception:  # diagnostics must never break a connection
        _LOGGER.debug("Could not describe the GATT table", exc_info=True)
    return table


class LionChiefClient:
    """Control one LionChief locomotive over BLE.

    Typical use::

        client = LionChiefClient(ble_device, advertisement_data, idle_timeout=120)
        unsubscribe = client.register_callback(lambda state: print(state.speed))
        await client.set_speed(10)      # connects, writes, updates state
        await client.stop()             # on shutdown

    Internal flags (read them before touching connection code):

    ``_user_disconnected``
        Set by :meth:`disconnect` (the Disconnect button). Suspends automatic
        reconnects until the next command.
    ``_stopped``
        Set by :meth:`stop`. The client can no longer be used.
    ``_pending_resume_speed``
        Speed to send again after an unexpected drop (only with
        ``resume_speed``). Cleared by any explicit speed command, by a
        deliberate disconnect and when reconnecting is given up.

    Locks, always taken in this order: ``_operation_lock`` (one GATT operation
    at a time: commands, queries, identity reads, idle release) and then
    ``_connect_lock`` (opening and closing connections).

    A connection is only ever closed in :meth:`_teardown`, and ``self._client``
    is cleared before the link is closed. The disconnect callback therefore
    recognises an unexpected drop by ``client is self._client``. Teardown runs
    in its own task, so a caller that gives up (a timeout) cannot leave a link
    half closed.

    State is committed while the operation lock is still held (the ``then``
    argument of :meth:`_send`), so commands and their state updates happen in
    the same order.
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
        write_mode: WriteMode | str = WriteMode.AUTO,
        checksum_mode: ChecksumMode | str = ChecksumMode.STANDARD,
        send_disconnect_notice: bool = True,
        sync_state: bool = False,
    ) -> None:
        """Initialise the client.

        ``identity`` is a Device Information record read on an earlier run; when
        given, the service is not read again. The other keyword arguments are
        settings and can be changed later, see :meth:`configure`.
        """
        self._ble_device = ble_device
        self._advertisement_data = advertisement_data
        self._identity = identity
        self._state = TrainState()
        if advertisement_data is not None:
            self._state.rssi = advertisement_data.rssi
        self._client: BleakClientWithServiceCache | None = None
        self._command_char: BleakGATTCharacteristic | None = None
        self._status_char: BleakGATTCharacteristic | None = None
        self._gatt: list[dict[str, Any]] | None = None
        self._supported: bool | None = None
        self._connect_lock = asyncio.Lock()
        self._operation_lock = asyncio.Lock()
        self._disconnect_timer: asyncio.TimerHandle | None = None
        self._user_disconnected = False
        self._stopped = False
        self._pending_resume_speed: int | None = None
        self._connect_failures = 0
        self._connect_retry_at = 0.0
        self._identity_attempts = 0
        # Bookkeeping that keeps a late answer from overriding a newer command:
        # every command gets the next sequence number, every field remembers
        # the number of the command that last set it, and every question
        # remembers the number that was current when it was asked.
        self._seq = 0
        self._field_seq: dict[Hashable, int] = {}
        self._query_seq: dict[int, int] = {}
        self._state_callbacks: list[StateCallback] = []
        self._frame_callbacks: list[FrameCallback] = []
        self._identity_callbacks: list[IdentityCallback] = []
        self._frames: deque[bytes] = deque(maxlen=FRAME_HISTORY_SIZE)
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._reconnect_task: asyncio.Task[None] | None = None
        self._reconnect_wake = asyncio.Event()
        self._post_connect_task: asyncio.Task[None] | None = None
        self.configure(
            idle_timeout=idle_timeout,
            always_connected=always_connected,
            resume_speed=resume_speed,
            write_mode=write_mode,
            checksum_mode=checksum_mode,
            send_disconnect_notice=send_disconnect_notice,
            sync_state=sync_state,
        )

    def configure(
        self,
        *,
        idle_timeout: float | None = DEFAULT_IDLE_TIMEOUT,
        always_connected: bool = False,
        resume_speed: bool = False,
        write_mode: WriteMode | str = WriteMode.AUTO,
        checksum_mode: ChecksumMode | str = ChecksumMode.STANDARD,
        send_disconnect_notice: bool = True,
        sync_state: bool = False,
    ) -> None:
        """Apply the settings; an open connection is kept.

        ``idle_timeout`` seconds after the last command (and only while the
        locomotive is stopped) the connection is released. ``None`` or ``0``
        disables the idle release. ``always_connected`` keeps the link up and
        reconnects whenever the locomotive is seen. ``resume_speed`` re-sends
        the last speed after an unexpected disconnect while moving.

        ``write_mode`` and ``checksum_mode`` are compatibility switches (see
        :class:`WriteMode` and :class:`ChecksumMode`). ``send_disconnect_notice``
        tells the locomotive before the link is closed on purpose. ``sync_state``
        asks the locomotive for its status and sound settings after connecting.
        """
        self._idle_timeout = idle_timeout if idle_timeout and idle_timeout > 0 else None
        self._always_connected = always_connected
        self._resume_speed = resume_speed
        self._write_mode = WriteMode(write_mode)
        self._checksum_mode = ChecksumMode(checksum_mode)
        self._send_disconnect_notice = send_disconnect_notice
        self._sync_state = sync_state
        if not resume_speed:
            self._pending_resume_speed = None
        if self.is_connected:
            # Starts, restarts or cancels the idle timer to match the settings.
            self._reset_disconnect_timer()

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
    def resume_pending(self) -> bool:
        """Return True while a speed waits to be re-sent after a dropped link.

        The train is not moving then, but it will be once the link is back.
        """
        return self._pending_resume_speed is not None

    @property
    def frames(self) -> tuple[bytes, ...]:
        """Return the most recent raw notification frames."""
        return tuple(self._frames)

    @property
    def gatt(self) -> list[dict[str, Any]] | None:
        """Return the services and characteristics seen on the last connection."""
        return self._gatt

    @property
    def supported(self) -> bool | None:
        """Return whether the device exposes the LionChief command characteristic.

        ``None`` until a connection has been made.
        """
        return self._supported

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------
    def set_ble_device_and_advertisement_data(
        self, ble_device: BLEDevice, advertisement_data: AdvertisementData | None
    ) -> None:
        """Remember the device object and RSSI of a fresh advertisement.

        The device object is what the next connection attempt uses. No
        callbacks are fired: signal strength is not locomotive state.
        """
        self._ble_device = ble_device
        self._advertisement_data = advertisement_data
        if advertisement_data is not None:
            self._state.rssi = advertisement_data.rssi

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
        await self._send(None)

    async def disconnect(self) -> None:
        """Release the locomotive so a remote or the app can take over.

        Automatic reconnection stays suspended until the next command.
        """
        self._user_disconnected = True
        self._pending_resume_speed = None
        self._cancel_reconnect()
        # Wait for a command that is being written instead of cutting it off.
        async with self._operation_lock:
            await self._execute_disconnect(notify_train=True)

    async def stop(self) -> None:
        """Shut the client down for good."""
        self._stopped = True
        self._pending_resume_speed = None
        self._cancel_reconnect()
        self._cancel_disconnect_timer()
        if self._post_connect_task is not None:
            self._post_connect_task.cancel()
        try:
            async with asyncio.timeout(STOP_TIMEOUT):
                await self._execute_disconnect(notify_train=True)
        except TimeoutError:
            # A connection attempt is still in flight; it closes its own link
            # when it notices the client was stopped.
            _LOGGER.debug("%s: Timed out waiting to close the connection", self.name)

    def async_request_connect(self, *, reset_backoff: bool = False) -> None:
        """Ask for a background connection (only in always-connected mode).

        Called when the locomotive is seen advertising and periodically by a
        watchdog. After failed attempts further requests are ignored for a
        growing pause; ``reset_backoff`` lifts the pause (use it when the
        locomotive has just reappeared).
        """
        if (
            not self._always_connected
            or self._stopped
            or self._user_disconnected
            or self.is_connected
        ):
            return
        if reset_backoff:
            self._connect_failures = 0
            self._connect_retry_at = 0.0
            # A reconnect that is waiting between attempts tries right away.
            self._reconnect_wake.set()
        if asyncio.get_running_loop().time() < self._connect_retry_at:
            return
        self._schedule_reconnect(RECONNECT_ATTEMPTS_ON_DEMAND)

    async def wait_until_synced(self, max_seconds: float = 10.0) -> None:
        """Wait for the housekeeping that follows a connection.

        Returns once the state queries have been sent and the Device
        Information service has been read, or after ``max_seconds``.
        """
        task = self._post_connect_task
        if task is not None and not task.done():
            await asyncio.wait({task}, timeout=max_seconds)

    # ------------------------------------------------------------------
    # Commands
    #
    # One method per command. Each one builds the frame with a helper from
    # protocol.py and sends it; ``then`` records the new value once the frame
    # has been written (the locomotive does not confirm commands, so this is
    # optimistic). Keep this pattern when adding commands.
    # ------------------------------------------------------------------
    async def set_speed(self, speed: int) -> None:
        """Set the speed (0 stops)."""
        # An explicit speed always wins over a speed waiting to be resumed.
        self._pending_resume_speed = None
        await self._send(speed_frame(speed), then=lambda: self._commit(speed=int(speed)))

    async def stop_train(self) -> None:
        """Stop the locomotive."""
        await self.set_speed(0)

    async def set_direction(self, direction: Direction | int) -> None:
        """Set the travel direction."""
        direction = Direction(direction)
        await self._send(direction_frame(direction), then=lambda: self._commit(direction=direction))

    async def set_bell(self, on: bool) -> None:
        """Ring or silence the bell."""
        await self._send(bell_frame(on), then=lambda: self._commit(bell=bool(on)))

    async def set_horn(self, on: bool) -> None:
        """Start or stop the horn/whistle."""
        await self._send(horn_frame(on), then=lambda: self._commit(horn=bool(on)))

    async def horn_pulse(self, duration: float = DEFAULT_HORN_PULSE) -> None:
        """Sound the horn for ``duration`` seconds."""
        await self.set_horn(True)
        try:
            await asyncio.sleep(duration)
        finally:
            await self.set_horn(False)

    async def set_lights(self, on: bool) -> None:
        """Turn the headlight on or off."""
        await self._send(lights_frame(on), then=lambda: self._commit(lights=bool(on)))

    async def set_smoke(self, on: bool) -> None:
        """Turn the smoke unit on or off (experimental command)."""
        await self._send(smoke_frame(on), then=lambda: self._commit(smoke=bool(on)))

    async def announce(self, index: int = 0) -> None:
        """Play announcement ``index`` (0 = random)."""
        await self._send(announce_frame(index))

    async def set_master_volume(self, volume: int) -> None:
        """Set the master volume (0-7)."""
        await self._send(
            master_volume_frame(volume), then=lambda: self._commit(master_volume=int(volume))
        )

    async def set_sound_volume(self, channel: SoundChannel | int, volume: int) -> None:
        """Set the volume (0-15) of one sound channel."""
        channel = SoundChannel(channel)
        await self._send(
            sound_volume_frame(channel, volume),
            then=lambda: self._commit_sound(channel, volume=int(volume)),
        )

    async def set_sound_pitch(self, channel: SoundChannel | int, pitch: int) -> None:
        """Set the pitch (-2..2) of one sound channel."""
        channel = SoundChannel(channel)
        # Validate now, so a bad value fails before anything is queued.
        sound_pitch_frame(channel, pitch)

        def frame() -> bytes:
            # The command carries the volume too. Built once the lock is held,
            # so a volume change queued just before this one is not undone.
            volume = self._state.sound_volumes.get(channel, DEFAULT_PITCH_VOLUME)
            return sound_pitch_frame(channel, pitch, volume)

        await self._send(frame, then=lambda: self._commit_sound(channel, pitch=int(pitch)))

    async def query_state(self) -> None:
        """Ask the locomotive for its status and sound settings.

        The answers arrive as notifications and update the state. This runs
        automatically after connecting when ``sync_state`` is on.
        """
        await self._send(status_query_frame(), expect=STATUS_OPCODE)
        await self._send(sound_settings_query_frame(), expect=SOUND_SETTINGS_OPCODE)

    async def send_raw(self, opcode: int, *arguments: int) -> bytes:
        """Send an arbitrary command and return the bytes that were written."""
        frame = build_frame(opcode, *arguments)
        await self._send(frame)
        return apply_checksum_mode(frame, self._checksum_mode)

    async def send_frame(self, frame: bytes) -> None:
        """Send a pre-built frame exactly as given (no checksum handling)."""
        if len(frame) < 2:
            raise ValueError("a frame needs at least the header and an opcode")
        await self._send(bytes(frame), raw=True)

    # ------------------------------------------------------------------
    # Internals: state bookkeeping
    # ------------------------------------------------------------------
    def _commit(self, **changes: Any) -> None:
        """Record values that were just sent to the locomotive.

        ``changes`` maps ``TrainState`` field names to their new values.
        """
        self._seq += 1
        for name, value in changes.items():
            setattr(self._state, name, value)
            self._field_seq[name] = self._seq
        self._fire_state_callbacks()

    def _commit_sound(
        self, channel: SoundChannel, *, volume: int | None = None, pitch: int | None = None
    ) -> None:
        """Record a volume and/or pitch that was just sent for one channel."""
        self._seq += 1
        if volume is not None:
            self._state.sound_volumes[channel] = volume
            self._field_seq["volume", channel] = self._seq
        if pitch is not None:
            self._state.sound_pitches[channel] = pitch
            self._field_seq["pitch", channel] = self._seq
        self._fire_state_callbacks()

    def _is_news(self, field: Hashable, asked_at: int | None) -> bool:
        """Return True when an answer may overwrite ``field``.

        ``asked_at`` is the sequence number that was current when the question
        was sent (``None`` for a frame nobody asked for). A field that was
        commanded after that already holds newer information.
        """
        return asked_at is None or self._field_seq.get(field, 0) <= asked_at

    # ------------------------------------------------------------------
    # Internals: sending
    #
    # _send -> _run_locked (tries) -> _ensure_connected + _write.
    # ------------------------------------------------------------------
    async def _send(
        self,
        frame: FrameSource | None,
        *,
        raw: bool = False,
        expect: int | None = None,
        then: Callable[[], None] | None = None,
    ) -> None:
        """Deliver one frame, connecting first when needed.

        ``frame=None`` only makes sure the connection is up. ``raw`` sends the
        bytes untouched. ``expect`` names the opcode of the answer a query
        triggers. ``then`` runs after the frame has been written, while the
        operation lock is still held; commands use it to commit their state.
        """
        # Any command re-enables automatic connection management.
        self._user_disconnected = False
        if self._operation_lock.locked():
            _LOGGER.debug("%s: Waiting for the previous command to finish", self.name)
        async with self._operation_lock:
            await self._run_locked(frame, raw, expect)
            if then is not None:
                then()

    async def _run_locked(self, frame: FrameSource | None, raw: bool, expect: int | None) -> None:
        for attempt in range(1, DEFAULT_ATTEMPTS + 1):
            last_attempt = attempt == DEFAULT_ATTEMPTS
            try:
                await self._ensure_connected()
                if frame is not None:
                    data = frame() if callable(frame) else frame
                    await self._write(data, raw=raw, expect=expect)
            except _CONNECT_GAVE_UP:
                # establish_connection has already retried; fail fast.
                await self._execute_disconnect(notify_train=False)
                raise
            except BLEAK_RETRY_EXCEPTIONS as err:
                _LOGGER.debug(
                    "%s: Attempt %s/%s failed: %s", self.name, attempt, DEFAULT_ATTEMPTS, err
                )
                if not self.is_connected or (last_attempt and isinstance(err, TimeoutError)):
                    # The link is gone, or it stayed silent on every try: clean
                    # up so that the next try (or command) starts fresh. A link
                    # that is still up is kept, because closing it would stop a
                    # moving train.
                    await self._execute_disconnect(notify_train=False)
                if last_attempt or self._user_disconnected:
                    # Out of tries, or the user asked to disconnect in the
                    # meantime: no new connection just for this command.
                    raise
                await asyncio.sleep(RETRY_BACKOFF)
            else:
                # The idle period starts when the command is done, not when it
                # started (connecting may have taken a while).
                if self.is_connected:
                    self._reset_disconnect_timer()
                return

    async def _write(self, frame: bytes, *, raw: bool = False, expect: int | None = None) -> None:
        client = self._client
        char = self._command_char
        if client is None or char is None or not client.is_connected:
            raise NotConnectedError(f"{self.name} is not connected")
        wire = frame if raw else apply_checksum_mode(frame, self._checksum_mode)
        if expect is not None:
            self._query_seq[expect] = self._seq
        _LOGGER.debug("%s: TX %s", self.name, frame_to_hex(wire))
        # Without a limit a link that went silent would block every later
        # command behind this one.
        async with asyncio.timeout(WRITE_TIMEOUT):
            await client.write_gatt_char(char, wire, response=self._write_mode.response)

    # ------------------------------------------------------------------
    # Internals: connecting
    # ------------------------------------------------------------------
    async def _ensure_connected(self) -> None:
        if self._stopped:
            raise ClientStoppedError(f"{self.name}: client has been stopped")
        if self.is_connected:
            self._reset_disconnect_timer()
            return
        if self._connect_lock.locked():
            _LOGGER.debug("%s: Waiting for the connection to complete", self.name)
        async with self._connect_lock:
            if self.is_connected:
                self._reset_disconnect_timer()
                return
            _LOGGER.debug("%s: Connecting (RSSI %s)", self.name, self.rssi)
            client = await self._connect_and_resolve()
            self._client = client
            try:
                await self._finish_setup(client)
            except BaseException:
                # Failed or cancelled half way (for example the caller's
                # timeout). Never keep a link that is only partly set up.
                if self._client is client:
                    self._client = None
                    self._command_char = None
                    self._status_char = None
                    self._create_background_task(
                        self._quietly("close a half-open connection", client.disconnect()),
                        "close",
                    )
                raise
            self._reset_disconnect_timer()
            self._connect_failures = 0
            self._connect_retry_at = 0.0
            _LOGGER.debug("%s: Connected", self.name)
            self._state.connected = True
            self._fire_state_callbacks()
            self._schedule_post_connect(client)

    async def _finish_setup(self, client: BleakClientWithServiceCache) -> None:
        """Subscribe to status frames and make sure the new link survived that."""
        if self._stopped:
            # stop() gave up waiting for this attempt.
            raise ClientStoppedError(f"{self.name}: client has been stopped")
        if self._status_char is not None:
            try:
                await client.start_notify(self._status_char, self._notification_handler)
            except BLEAK_RETRY_EXCEPTIONS as err:
                # Status notifications are useful but not required.
                _LOGGER.debug("%s: Could not subscribe to status frames: %s", self.name, err)
        if self._client is not client or not client.is_connected:
            # The link dropped while it was being set up (the disconnect
            # callback has already cleaned up). Let the caller try again.
            raise BleakError(f"{self.name}: connection lost during setup")

    async def _connect_and_resolve(self) -> BleakClientWithServiceCache:
        """Connect and resolve the characteristics, clearing a stale cache once."""
        for attempt in range(2):
            client = await establish_connection(
                # Looked up at call time: Home Assistant replaces this class
                # with a wrapper that picks the best adapter or proxy.
                bleak_retry_connector.BleakClientWithServiceCache,
                self._ble_device,
                self.name,
                self._disconnected,
                use_services_cache=True,
                ble_device_callback=lambda: self._ble_device,
            )
            self._gatt = describe_gatt(client.services)
            try:
                self._resolve_characteristics(client.services)
            except CharacteristicMissingError:
                first_attempt = attempt == 0
                if first_attempt:
                    _LOGGER.debug(
                        "%s: Command characteristic missing, clearing cache and retrying",
                        self.name,
                    )
                # Shielded for the same reason as _execute_disconnect: nothing
                # else knows about this link yet.
                await asyncio.shield(
                    self._create_background_task(
                        self._close_unusable(client, clear_cache=first_attempt), "close"
                    )
                )
                if first_attempt:
                    continue
                self._supported = False
                raise
            self._supported = True
            return client
        raise CharacteristicMissingError(self.name)  # pragma: no cover - loop always returns

    async def _close_unusable(
        self, client: BleakClientWithServiceCache, *, clear_cache: bool
    ) -> None:
        """Close a link that lacks the command characteristic.

        The cached services are cleared first when asked: a stale cache is the
        usual reason for a characteristic that seems to be missing.
        """
        if clear_cache:
            await self._quietly("clear the service cache", client.clear_cache())
        await self._quietly("disconnect", client.disconnect())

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

    # ------------------------------------------------------------------
    # Internals: housekeeping after a connection is up
    #
    # Runs as a background task so the command that opened the connection is
    # not delayed. Every GATT operation takes the operation lock on its own,
    # so user commands slip in between. Nothing here resets the idle timer or
    # reconnects: if the link goes away the task simply ends.
    # ------------------------------------------------------------------
    def _schedule_post_connect(self, client: BleakClientWithServiceCache) -> None:
        # Asking is pointless when the answers cannot be heard.
        wants_sync = self._sync_state and self._status_char is not None
        wants_identity = self._identity is None and self._identity_attempts < MAX_IDENTITY_ATTEMPTS
        if not wants_sync and not wants_identity:
            return
        if self._post_connect_task is not None and not self._post_connect_task.done():
            self._post_connect_task.cancel()
        self._post_connect_task = self._create_background_task(
            self._post_connect(client, wants_sync, wants_identity), "post-connect"
        )

    async def _post_connect(
        self, client: BleakClientWithServiceCache, wants_sync: bool, wants_identity: bool
    ) -> None:
        if wants_sync:
            for frame, expect in (
                (status_query_frame(), STATUS_OPCODE),
                (sound_settings_query_frame(), SOUND_SETTINGS_OPCODE),
            ):
                async with self._operation_lock:
                    if self._client is not client or not client.is_connected:
                        return
                    try:
                        await self._write(frame, expect=expect)
                    except BLEAK_RETRY_EXCEPTIONS as err:
                        _LOGGER.debug("%s: State query failed: %s", self.name, err)
                        break
        if wants_identity:
            await self._read_identity(client)

    async def _read_identity(self, client: BleakClientWithServiceCache) -> None:
        """Read the Device Information service (model, firmware, serial...)."""
        services = client.services
        if services.get_service(DEVICE_INFORMATION_SERVICE_UUID) is None:
            _LOGGER.debug("%s: No Device Information service", self.name)
            self._set_identity(DeviceIdentity())
            return
        self._identity_attempts += 1
        values: dict[str, str | None] = {}
        complete = True
        for field_name, uuid in _IDENTITY_CHARACTERISTICS.items():
            char = services.get_characteristic(uuid)
            if char is None:
                continue
            async with self._operation_lock:
                if self._client is not client or not client.is_connected:
                    complete = False
                    break
                try:
                    async with asyncio.timeout(IDENTITY_READ_TIMEOUT):
                        values[field_name] = _decode_string(await client.read_gatt_char(char))
                except BLEAK_RETRY_EXCEPTIONS as err:
                    complete = False
                    _LOGGER.debug("%s: Could not read %s: %s", self.name, field_name, err)
                    if isinstance(err, TimeoutError):
                        # Do not keep commands waiting behind reads that hang.
                        break
        identity = DeviceIdentity(**values)
        if not complete and (identity.is_empty or self._identity_attempts < MAX_IDENTITY_ATTEMPTS):
            # Something could not be read. A later connection tries again; only
            # after several attempts is a partial answer accepted, because the
            # identity is stored and never asked for again.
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
    # the link. _teardown is the single place that closes a connection;
    # _disconnected handles bleak telling us the link dropped.
    # ------------------------------------------------------------------
    def _reset_disconnect_timer(self) -> None:
        self._cancel_disconnect_timer()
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
            self._reset_disconnect_timer()
            return
        self._create_background_task(self._release_if_idle(), "idle-release")

    async def _release_if_idle(self) -> None:
        # Taking the operation lock lets a command that is being sent finish
        # first. That command re-arms the idle timer, which tells us to stay.
        async with self._operation_lock:
            if (
                self._disconnect_timer is not None
                or self._state.moving
                or self._always_connected
                or self._idle_timeout is None
                or self._stopped
            ):
                return
            _LOGGER.debug(
                "%s: Releasing connection after %s seconds idle", self.name, self._idle_timeout
            )
            await self._execute_disconnect(notify_train=True)

    async def _execute_disconnect(self, *, notify_train: bool) -> None:
        """Close the link (if any) and mark the locomotive as released.

        The work happens in its own task and is shielded: if the caller is
        cancelled (a timeout) the link is still closed properly. Otherwise a
        connection could stay open with nothing left that knows about it.
        """
        await asyncio.shield(
            self._create_background_task(self._teardown(notify_train), "disconnect")
        )

    async def _teardown(self, notify_train: bool) -> None:
        async with self._connect_lock:
            self._cancel_disconnect_timer()
            client = self._client
            command_char = self._command_char
            # Cleared before the link is closed, so the disconnect callback
            # knows this was on purpose.
            self._client = None
            self._command_char = None
            self._status_char = None
            try:
                if client is not None and client.is_connected:
                    if notify_train and self._send_disconnect_notice and command_char is not None:
                        notice = apply_checksum_mode(disconnect_frame(), self._checksum_mode)
                        _LOGGER.debug("%s: TX %s", self.name, frame_to_hex(notice))
                        await self._quietly(
                            "send the disconnect notice",
                            client.write_gatt_char(
                                command_char, notice, response=self._write_mode.response
                            ),
                        )
                    await self._quietly("disconnect", client.disconnect())
            finally:
                self._mark_released()

    async def _quietly(self, what: str, step: Awaitable[Any]) -> None:
        """Run one teardown step; a failure is logged, never raised."""
        try:
            async with asyncio.timeout(TEARDOWN_STEP_TIMEOUT):
                await step
        except BLEAK_RETRY_EXCEPTIONS as err:
            _LOGGER.debug("%s: Could not %s: %s", self.name, what, err)

    def _mark_released(self) -> None:
        """Record that no controller holds the locomotive any more.

        A LionChief locomotive stops and silences its horn when its controller
        goes away, so the state has to say so whatever the reason the link
        ended.
        """
        state = self._state
        changed = state.connected or state.speed != 0 or bool(state.horn)
        state.connected = False
        state.speed = 0
        if state.horn:
            state.horn = False
        self._query_seq.clear()
        if changed:
            self._fire_state_callbacks()

    def _disconnected(self, client: BleakClientWithServiceCache) -> None:
        """Handle the bleak disconnect callback."""
        if client is not self._client:
            # A link we closed ourselves or already replaced.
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
        active = not (self._stopped or self._user_disconnected)
        if active and previous_speed and self._resume_speed:
            # Set before _mark_released runs the state callbacks, so they can
            # tell that the train will move again (``resume_pending``).
            self._pending_resume_speed = previous_speed
        self._mark_released()
        if not active:
            return
        if self._always_connected:
            self._schedule_reconnect(RECONNECT_ATTEMPTS_ALWAYS_CONNECTED)
        elif previous_speed:
            self._schedule_reconnect(RECONNECT_ATTEMPTS_ON_DEMAND)

    # ------------------------------------------------------------------
    # Internals: reconnecting
    #
    # Only one reconnect task runs at a time. Attempts back off exponentially
    # and stop as soon as the user disconnects or the client is stopped.
    # ------------------------------------------------------------------
    def _schedule_reconnect(self, attempts: int) -> None:
        if self._reconnect_task is not None and not self._reconnect_task.done():
            return
        self._reconnect_task = self._create_background_task(self._reconnect(attempts), "reconnect")

    def _cancel_reconnect(self) -> None:
        if self._reconnect_task is not None and not self._reconnect_task.done():
            self._reconnect_task.cancel()
        self._reconnect_task = None

    async def _reconnect(self, attempts: int) -> None:
        delay = RECONNECT_DELAY
        for attempt in range(1, attempts + 1):
            await self._pause_before_reconnect(delay)
            if self._stopped or self._user_disconnected:
                return
            if not self.is_connected:
                try:
                    await self._ensure_connected()
                except Exception as err:
                    # Anything can go wrong underneath (the Bluetooth service
                    # restarting, for one). Keep trying, but do not hide errors
                    # that are not ordinary connection failures.
                    expected = isinstance(err, _CONNECTION_ERRORS)
                    _LOGGER.log(
                        logging.DEBUG if expected else logging.WARNING,
                        "%s: Reconnect attempt %s/%s failed: %s",
                        self.name,
                        attempt,
                        attempts,
                        err,
                        exc_info=not expected,
                    )
                    self._note_connect_failure()
                    delay = min(delay * 2, RECONNECT_MAX_DELAY)
                    continue
                _LOGGER.info("%s: Reconnected", self.name)
            # Also reached when a command reconnected before we got to it.
            await self._resume_pending_speed()
            return
        _LOGGER.debug("%s: Giving up reconnecting after %s attempts", self.name, attempts)
        # Never set a train in motion long after the fact.
        self._pending_resume_speed = None

    async def _pause_before_reconnect(self, delay: float) -> None:
        """Wait ``delay`` seconds, or less when the locomotive is seen again."""
        self._reconnect_wake.clear()
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(delay):
                await self._reconnect_wake.wait()

    def _note_connect_failure(self) -> None:
        self._connect_failures += 1
        pause = min(
            CONNECT_REQUEST_BACKOFF * 2 ** (self._connect_failures - 1),
            CONNECT_REQUEST_MAX_BACKOFF,
        )
        self._connect_retry_at = asyncio.get_running_loop().time() + pause

    async def _resume_pending_speed(self) -> None:
        speed = self._pending_resume_speed
        self._pending_resume_speed = None
        if not speed:
            return
        _LOGGER.info("%s: Resuming speed %s", self.name, speed)
        try:
            await self._send(speed_frame(speed), then=lambda: self._commit(speed=speed))
        except _CONNECTION_ERRORS as err:
            _LOGGER.debug("%s: Could not resume speed: %s", self.name, err)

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
        changed = self._state.last_frame != raw
        self._state.last_frame = raw
        if isinstance(parsed, StatusUpdate):
            changed |= self._adopt_status(parsed, self._query_seq.pop(STATUS_OPCODE, None))
        elif isinstance(parsed, SoundSettings):
            changed |= self._adopt_sound_settings(
                parsed, self._query_seq.pop(SOUND_SETTINGS_OPCODE, None)
            )
        if changed:
            self._fire_state_callbacks()
        for callback in list(self._frame_callbacks):
            try:
                callback(raw, parsed)
            except Exception:
                _LOGGER.exception("%s: Error in frame callback", self.name)

    def _adopt_status(self, status: StatusUpdate, asked_at: int | None) -> bool:
        """Copy a status answer into the state; return True if anything changed.

        Direction, headlight and bell are taken over. The reported speed is
        only kept in ``last_status``: nobody has established whether the
        locomotive reports the speed it was told or the speed it is doing right
        now, and a wrong "moving" would keep the idle release from ever
        happening. Our own commands are the only source for ``state.speed``.
        """
        state = self._state
        before = (state.direction, state.lights, state.bell, state.last_status)
        state.last_status = status
        if self._is_news("direction", asked_at):
            state.direction = status.direction
        if self._is_news("lights", asked_at):
            state.lights = status.lights
        if self._is_news("bell", asked_at):
            state.bell = status.bell
        return before != (state.direction, state.lights, state.bell, state.last_status)

    def _adopt_sound_settings(self, settings: SoundSettings, asked_at: int | None) -> bool:
        """Copy a sound settings answer into the state; return True if anything changed."""
        state = self._state
        before = (dict(state.sound_volumes), dict(state.sound_pitches))
        for channel, volume in settings.volumes.items():
            if self._is_news(("volume", channel), asked_at):
                state.sound_volumes[channel] = volume
        for channel, pitch in settings.pitches.items():
            if self._is_news(("pitch", channel), asked_at):
                state.sound_pitches[channel] = pitch
        return before != (state.sound_volumes, state.sound_pitches)

    def _fire_state_callbacks(self) -> None:
        for callback in list(self._state_callbacks):
            try:
                callback(self._state)
            except Exception:
                _LOGGER.exception("%s: Error in state callback", self.name)

    def _create_background_task(
        self, coro: Coroutine[Any, Any, None], purpose: str
    ) -> asyncio.Task[None]:
        task = asyncio.get_running_loop().create_task(
            coro, name=f"lionchief {self.address} {purpose}"
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_task_done)
        return task

    def _background_task_done(self, task: asyncio.Task[Any]) -> None:
        self._background_tasks.discard(task)
        if task.cancelled():
            return
        if (error := task.exception()) is not None:
            # Without this an unexpected error would vanish silently.
            _LOGGER.error(
                "%s: Unexpected error in background task %s",
                self.name,
                task.get_name(),
                exc_info=error,
            )
