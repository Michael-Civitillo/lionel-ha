"""Push coordinator that bridges the BLE client and Home Assistant.

There is no polling of the locomotive. The client fires a callback whenever
the locomotive state changes (a command was sent or an answer arrived) and the
coordinator passes it to the entities with ``async_set_updated_data``.

The coordinator also owns everything that needs Home Assistant APIs but
relates to the locomotive as a whole:

* availability (see below) and fresh ``BLEDevice`` objects for the client;
* the ``lionchief_frame`` event for every notification;
* storing the Device Information strings in the config entry and on the
  device, and reloading when they reveal a different locomotive family;
* repair issues for a device that does not accept LionChief commands and for
  a locomotive that only listen-only adapters can hear;
* reloading the entry when the options require it, once that is safe (see
  ``async_reload_when_safe``).

Availability
------------
A locomotive is available while we hold its connection or while it is *seen*.
A connected locomotive does not advertise, and Home Assistant only reports an
advertisement when it differs from the previous one, so "seen" needs care:

* a reported advertisement from an adapter that can connect marks it seen;
* Home Assistant's unavailable tracking marks it unseen (also while it is
  connected; the connection keeps it available until it ends);
* when a connection ends, the locomotive counts as seen for ``RELEASE_GRACE``
  seconds. If it is not heard again by then it is marked unseen (power cut);
* every ``PRESENCE_INTERVAL`` the coordinator checks when the locomotive was
  last heard. Home Assistant records that time even for advertisements it does
  not report, so this notices a locomotive that came back with the same
  advertisement as before. The same check keeps "always connected" trying.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    MONOTONIC_TIME,
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    ATTR_ADDRESS,
    ATTR_DEVICE_ID,
    ATTR_FRAME,
    ATTR_OPCODE,
    ATTR_PARSED,
    COMPATIBILITY_REPORT_URL,
    CONF_IDENTITY,
    CONF_LOCAL_NAME,
    CONF_LOCOMOTIVE_TYPE,
    DOMAIN,
    EVENT_FRAME,
    HARDWARE_GUIDE_URL,
    ISSUE_NO_CONNECTABLE_ADAPTER,
    ISSUE_UNSUPPORTED_DEVICE,
)
from .lionchief_ble.client import LionChiefClient
from .lionchief_ble.models import DeviceIdentity, TrainState
from .lionchief_ble.protocol import ParsedFrame, frame_to_hex
from .profiles import Profile, resolve_profile

if TYPE_CHECKING:
    from .models import LionChiefConfigEntry

_LOGGER = logging.getLogger(__name__)

# How often the coordinator checks when the locomotive was last heard.
PRESENCE_INTERVAL = timedelta(seconds=15)
# After a connection ends, how long the locomotive may take to advertise again.
RELEASE_GRACE = 30.0
# How long only listen-only adapters must hear the locomotive before the
# repair issue is raised (a connectable adapter may simply not have caught up).
LISTEN_ONLY_GRACE = 60.0
# The same frame is reported as an event at most once in this many seconds.
FRAME_EVENT_INTERVAL = 1.0


@callback
def adapter_name(hass: HomeAssistant, source: str) -> str:
    """Return a readable name for the adapter or proxy with the given source."""
    scanner = bluetooth.async_scanner_by_source(hass, source)
    return scanner.name if scanner is not None else source


class LionChiefCoordinator(DataUpdateCoordinator[TrainState]):
    """Fan out client state changes to entities and track availability."""

    config_entry: LionChiefConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: LionChiefConfigEntry,
        client: LionChiefClient,
        profile: Profile,
        *,
        seen: bool = True,
    ) -> None:
        """Initialise the coordinator.

        ``seen`` tells whether an adapter that can connect saw the locomotive
        at setup.
        """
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
        self._seen = seen
        # Only advertisements heard after this (monotonic) time count as a sighting.
        self._heard_after: float | None = None
        # When the last connection ended, until the locomotive is heard again.
        self._released_at: float | None = None
        self._was_connected = False
        # Since when only listen-only adapters hear the locomotive.
        self._listen_only_since: float | None = None
        # The latest advertisement from an adapter that can connect. Home
        # Assistant forgets it while the locomotive is connected (it stops
        # advertising), so the diagnostic sensors fall back to this copy.
        self.last_service_info = bluetooth.async_last_service_info(
            hass, self.address, connectable=True
        )
        # A reload waits while this many commands are running (see
        # async_reload_when_safe); once scheduled, new commands are refused.
        self._commands_running = 0
        self._reload_pending = False
        self._reload_scheduled = False
        self._issues: set[str] = set()
        self._last_event: tuple[bytes, float] | None = None

    @property
    def available(self) -> bool:
        """Return True while the locomotive is reachable."""
        return self._seen or self.client.is_connected

    @property
    def locomotive_name(self) -> str:
        """Return the name used in messages (the config entry title)."""
        return self.config_entry.title

    @property
    def reload_scheduled(self) -> bool:
        """Return True once a reload is on its way; commands are refused then."""
        return self._reload_scheduled

    @property
    def identity(self) -> DeviceIdentity | None:
        """Return the device identity from the client or the stored entry data."""
        if self.client.identity is not None:
            return self.client.identity
        return DeviceIdentity.from_dict(self.config_entry.data.get(CONF_IDENTITY))

    async def _async_update_data(self) -> TrainState:
        """Return the current state.

        The client pushes every change, so there is nothing to fetch. This only
        runs when something asks for a refresh (``homeassistant.update_entity``).
        """
        return self.client.state

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Subscribe to client and Bluetooth events; returns an unsubscribe callable.

        Called once from ``async_setup_entry`` and undone automatically when
        the entry unloads (``entry.async_on_unload``).
        """
        unsubscribers = [
            self.client.register_callback(self._handle_state),
            self.client.register_frame_callback(self._handle_frame),
            self.client.register_identity_callback(self._handle_identity),
            # connectable=False: also hear listen-only adapters, so the user
            # can be told why a locomotive they can see cannot be controlled.
            bluetooth.async_register_callback(
                self.hass,
                self._handle_advertisement,
                BluetoothCallbackMatcher(address=self.address, connectable=False),
                BluetoothScanningMode.PASSIVE,
            ),
            bluetooth.async_track_unavailable(
                self.hass, self._handle_unavailable, self.address, connectable=True
            ),
            async_track_time_interval(
                self.hass,
                self._async_presence_tick,
                PRESENCE_INTERVAL,
                name=f"{DOMAIN} {self.address} presence",
                cancel_on_shutdown=True,
            ),
        ]
        if self.client.always_connected and self.available:
            self.client.async_request_connect(reset_backoff=True)

        @callback
        def _unsubscribe() -> None:
            for unsubscribe in unsubscribers:
                unsubscribe()

        return _unsubscribe

    # ------------------------------------------------------------------
    # Client callbacks
    # ------------------------------------------------------------------
    @callback
    def _handle_state(self, state: TrainState) -> None:
        connected = state.connected
        if connected and not self._was_connected:
            # The command characteristic was found and an adapter connected.
            self._listen_only_since = None
            self._async_delete_issue(ISSUE_UNSUPPORTED_DEVICE)
            self._async_delete_issue(ISSUE_NO_CONNECTABLE_ADAPTER)
        elif not connected and self._was_connected:
            # A released locomotive advertises again within a second or two,
            # unless its power was cut. _async_check_presence decides which.
            now = MONOTONIC_TIME()
            self._released_at = now
            self._heard_after = now
            self._seen = True
        self._was_connected = connected
        if self._reload_pending:
            self.async_reload_when_safe()
        self.async_set_updated_data(state)

    @callback
    def _handle_frame(self, raw: bytes, parsed: ParsedFrame) -> None:
        now = self.hass.loop.time()
        last = self._last_event
        if last is not None and last[0] == raw and now - last[1] < FRAME_EVENT_INTERVAL:
            # Some locomotives repeat a frame; do not flood the event bus.
            return
        self._last_event = (raw, now)
        device = self._device_entry()
        data: dict[str, Any] = {
            ATTR_ADDRESS: self.address,
            ATTR_DEVICE_ID: device.id if device else None,
            ATTR_FRAME: frame_to_hex(raw),
            ATTR_OPCODE: raw[1] if len(raw) > 1 else None,
            ATTR_PARSED: parsed.as_dict(),
        }
        self.hass.bus.async_fire(EVENT_FRAME, data)

    @callback
    def _handle_identity(self, identity: DeviceIdentity) -> None:
        """Store the Device Information strings and show them on the device."""
        entry = self.config_entry
        if entry.data.get(CONF_IDENTITY) != identity.as_dict():
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_IDENTITY: identity.as_dict()}
            )
        if identity.is_empty:
            return
        if (device := self._device_entry()) is not None:
            dr.async_get(self.hass).async_update_device(
                device.id,
                model=identity.model_number or device.model,
                sw_version=identity.firmware_revision or device.sw_version,
                hw_version=identity.hardware_revision or device.hw_version,
                serial_number=identity.serial_number or device.serial_number,
                manufacturer=identity.manufacturer_name or device.manufacturer,
            )
        profile = resolve_profile(
            entry.options.get(CONF_LOCOMOTIVE_TYPE), identity, entry.data.get(CONF_LOCAL_NAME)
        )
        if profile.key != self.profile.key:
            _LOGGER.info(
                "%s identifies as %s; reloading to offer its features",
                self.locomotive_name,
                profile.name,
            )
            self.async_reload_when_safe()

    # ------------------------------------------------------------------
    # Bluetooth callbacks and the presence check
    # ------------------------------------------------------------------
    @callback
    def _handle_advertisement(
        self, service_info: BluetoothServiceInfoBleak, change: BluetoothChange
    ) -> None:
        if service_info.connectable:
            self._async_heard(service_info)
            # Only a locomotive that just came back lifts the client's pause
            # after failed connection attempts; otherwise a device that keeps
            # refusing connections would be retried on every advertisement.
            self.client.async_request_connect(reset_backoff=self._async_mark_back())
        self._async_check_listen_only()

    @callback
    def _handle_unavailable(self, service_info: BluetoothServiceInfoBleak) -> None:
        # Also while connected: the connection keeps the entities available
        # and once it ends the locomotive has to be heard again.
        _LOGGER.debug("%s: No longer seen by an adapter", self.locomotive_name)
        self._heard_after = service_info.time
        self._released_at = None
        self._async_set_seen(False)

    @callback
    def _async_presence_tick(self, _now: datetime) -> None:
        self._async_check_presence()
        self._async_check_listen_only()
        if self.client.supported is False:
            self.async_report_unsupported()
        if self.client.always_connected and self._seen and not self.client.is_connected:
            # Advertisements identical to the previous one are not reported,
            # so do not wait for one to reconnect. The client backs off.
            self.client.async_request_connect()
        if self._reload_pending:
            # A resume that gave up changes nothing the callbacks would see.
            self.async_reload_when_safe()

    @callback
    def _async_check_presence(self) -> None:
        """Mark the locomotive seen or unseen from the time it was last heard."""
        if self.client.is_connected:
            return
        info = bluetooth.async_last_service_info(self.hass, self.address, connectable=True)
        if info is not None and (self._heard_after is None or info.time > self._heard_after):
            self._async_heard(info)
            if self._async_mark_back():
                self.client.async_request_connect(reset_backoff=True)
            return
        if self._released_at is not None and MONOTONIC_TIME() - self._released_at >= RELEASE_GRACE:
            _LOGGER.debug(
                "%s: Not heard since the connection ended; marking unavailable",
                self.locomotive_name,
            )
            self._released_at = None
            self._async_set_seen(False)

    @callback
    def _async_check_listen_only(self) -> None:
        """Raise a repair issue when only listen-only adapters hear the locomotive."""
        if self.client.is_connected or bluetooth.async_address_present(
            self.hass, self.address, connectable=True
        ):
            self._listen_only_since = None
            self._async_delete_issue(ISSUE_NO_CONNECTABLE_ADAPTER)
            return
        info = bluetooth.async_last_service_info(self.hass, self.address, connectable=False)
        if info is None:
            # Nobody hears it right now; that says nothing about the adapters.
            self._listen_only_since = None
            return
        now = MONOTONIC_TIME()
        if self._listen_only_since is None:
            self._listen_only_since = now
        elif now - self._listen_only_since >= LISTEN_ONLY_GRACE:
            self._async_create_issue(
                ISSUE_NO_CONNECTABLE_ADAPTER,
                learn_more_url=HARDWARE_GUIDE_URL,
                adapter=adapter_name(self.hass, info.source),
            )

    @callback
    def _async_heard(self, service_info: BluetoothServiceInfoBleak) -> None:
        """Keep a fresh advertisement from an adapter that can connect."""
        self.last_service_info = service_info
        # The next connection uses this device object: the best adapter may change.
        self.client.set_ble_device_and_advertisement_data(
            service_info.device, service_info.advertisement
        )

    @callback
    def _async_mark_back(self) -> bool:
        """Mark the locomotive seen after an advertisement.

        Returns True when it has just come back: it was not seen, or this is
        the first advertisement since a connection ended.
        """
        back = not self._seen or self._released_at is not None
        self._released_at = None
        if not self._seen:
            _LOGGER.debug("%s: Locomotive is back", self.locomotive_name)
            self._async_set_seen(True)
        return back

    @callback
    def _async_set_seen(self, seen: bool) -> None:
        if seen != self._seen:
            self._seen = seen
            self.async_update_listeners()

    # ------------------------------------------------------------------
    # Repairs and reloads
    # ------------------------------------------------------------------
    @callback
    def async_report_unsupported(self) -> None:
        """Raise the repair issue for a device without the LionChief command characteristic."""
        self._async_create_issue(ISSUE_UNSUPPORTED_DEVICE, learn_more_url=COMPATIBILITY_REPORT_URL)

    @callback
    def async_command_started(self) -> None:
        """Note that a command is running; a reload waits for it to finish."""
        self._commands_running += 1

    @callback
    def async_command_finished(self) -> None:
        """Note that a command has finished and carry out a reload that waited for it."""
        self._commands_running -= 1
        if self._reload_pending:
            self.async_reload_when_safe()

    @callback
    def async_reload_when_safe(self) -> None:
        """Reload the entry now, or as soon as it is safe.

        A reload closes the connection, and a LionChief locomotive stops when
        its connection goes away. So the reload waits while the train moves,
        while a speed waits to be resumed after a dropped link and while a
        command runs (it may set the train moving). The state callback, the
        end of a command and the presence check try again. Once the reload is
        scheduled, new commands are refused until the entry is set up again.
        """
        if self._reload_scheduled:
            return
        if self.hass.is_stopping or self.config_entry.state is not ConfigEntryState.LOADED:
            # Unloading or shutting down: there is nothing left to reload.
            self._reload_pending = False
            return
        if self.client.state.moving or self.client.resume_pending or self._commands_running:
            if not self._reload_pending:
                _LOGGER.debug("%s: Reloading once the train has stopped", self.locomotive_name)
            self._reload_pending = True
            return
        self._reload_pending = False
        self._reload_scheduled = True
        self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)

    @callback
    def _async_create_issue(self, key: str, *, learn_more_url: str, **placeholders: str) -> None:
        if key in self._issues:
            return
        self._issues.add(key)
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{key}_{self.config_entry.entry_id}",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=key,
            translation_placeholders={"name": self.locomotive_name, **placeholders},
            learn_more_url=learn_more_url,
        )

    @callback
    def _async_delete_issue(self, key: str) -> None:
        # Also deletes an issue raised before a restart or reload.
        self._issues.discard(key)
        ir.async_delete_issue(self.hass, DOMAIN, f"{key}_{self.config_entry.entry_id}")

    @callback
    def _device_entry(self) -> dr.DeviceEntry | None:
        """Return the locomotive's device; every entry has exactly one."""
        devices = dr.async_entries_for_config_entry(
            dr.async_get(self.hass), self.config_entry.entry_id
        )
        return devices[0] if devices else None
