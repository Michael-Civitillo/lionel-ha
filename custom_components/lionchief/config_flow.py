"""Config and options flows for the Lionel LionChief integration.

Ways into the config flow:

* ``async_step_bluetooth``: Home Assistant discovered a locomotive through the
  matchers in ``manifest.json``. We set the unique id (the address) and ask
  the user to confirm (``async_step_bluetooth_confirm``); discovery must never
  create an entry silently.
* ``async_step_user``: the user clicked "Add integration". We list the
  locomotives currently seen by adapters that can connect. When none is found,
  or the user ticks "not listed", ``async_step_not_listed`` offers three ways
  on: search again, pick from every Bluetooth device in range
  (``async_step_pick_device``, for locomotives that advertise differently) or
  type the address (``async_step_manual``).

Before listing anything the user step checks the adapters. Without one that
can connect it aborts with ``no_connectable_adapter``. When a locomotive is
only heard by listen-only adapters (Shelly devices, some Zigbee coordinators
with Bluetooth) ``async_step_listen_only`` explains why it cannot be
controlled and still lets the user add it by address.

``LionChiefOptionsFlow`` is the options form. Saving does not reload the
entry: ``_async_update_listener`` in ``__init__.py`` applies the new options
to the running client.

No connection is attempted during the flow: the locomotive may be unpowered,
and everything needed (address and name) is in the advertisement.
"""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
import voluptuous as vol

from .const import (
    CONF_ALWAYS_CONNECTED,
    CONF_ANNOUNCEMENT_COUNT,
    CONF_CHECKSUM_MODE,
    CONF_HORN_PULSE_DURATION,
    CONF_IDLE_TIMEOUT,
    CONF_LOCAL_NAME,
    CONF_LOCOMOTIVE_TYPE,
    CONF_NOT_LISTED,
    CONF_RESUME_SPEED,
    CONF_SEND_DISCONNECT_NOTICE,
    CONF_SYNC_STATE,
    CONF_WRITE_MODE,
    DEFAULT_ALWAYS_CONNECTED,
    DEFAULT_CHECKSUM_MODE,
    DEFAULT_HORN_PULSE_DURATION,
    DEFAULT_IDLE_TIMEOUT,
    DEFAULT_RESUME_SPEED,
    DEFAULT_SEND_DISCONNECT_NOTICE,
    DEFAULT_SYNC_STATE,
    DEFAULT_WRITE_MODE,
    DOMAIN,
    HARDWARE_GUIDE_URL,
    MAX_ANNOUNCEMENT_COUNT,
    MIN_ANNOUNCEMENT_COUNT,
    SECTION_ADVANCED,
)
from .coordinator import adapter_name
from .lionchief_ble.const import LOCAL_NAME_PREFIX, SERVICE_UUID
from .lionchief_ble.models import WriteMode
from .lionchief_ble.protocol import ChecksumMode
from .profiles import DEFAULT_PROFILE, LocomotiveType

_MAC_DIGITS = re.compile(r"[0-9A-F]{12}")
_MAC_SEPARATORS = re.compile(r"[:\-.\s]")
# macOS hides Bluetooth addresses and reports a per-computer UUID instead.
_MACOS_UUID = re.compile(r"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}")


def is_lionchief(service_info: BluetoothServiceInfoBleak) -> bool:
    """Return True when an advertisement belongs to a LionChief locomotive."""
    uuids = {uuid.lower() for uuid in service_info.service_uuids}
    if SERVICE_UUID in uuids:
        return True
    if uuids:
        # Advertises services, but not ours.
        return False
    return (local_name(service_info) or "").startswith(LOCAL_NAME_PREFIX)


def local_name(service_info: BluetoothServiceInfoBleak) -> str | None:
    """Return the advertised name, or None when the device did not send one.

    Home Assistant fills ``name`` with the address when no name was advertised.
    """
    name = service_info.name
    if not name or name.upper() == service_info.address.upper():
        return None
    return name


def short_name(address: str) -> str:
    """Return a fallback name such as ``LionChief 754D`` built from the address."""
    return f"LionChief {_MAC_SEPARATORS.sub('', address).upper()[-4:]}"


def display_name(service_info: BluetoothServiceInfoBleak) -> str:
    """Return a friendly name for a discovered device."""
    if (name := local_name(service_info)) is not None:
        return name
    return short_name(service_info.address)


def normalize_address(text: str) -> str | None:
    """Return the address in Home Assistant's form, or None when it is not one.

    Accepts ``aa:bb:cc:dd:ee:ff``, ``AA-BB-CC-DD-EE-FF``, ``aabbccddeeff`` and
    the UUIDs macOS uses instead of addresses.
    """
    cleaned = text.strip().upper()
    if _MACOS_UUID.fullmatch(cleaned):
        return cleaned
    digits = _MAC_SEPARATORS.sub("", cleaned)
    if not _MAC_DIGITS.fullmatch(digits):
        return None
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


class LionChiefConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle discovery and manual setup of a locomotive."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise the flow."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered: dict[str, BluetoothServiceInfoBleak] = {}
        # A locomotive that only listen-only adapters hear (see async_step_listen_only).
        self._listen_only: BluetoothServiceInfoBleak | None = None

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a locomotive discovered by the Bluetooth integration."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        if not is_lionchief(discovery_info):
            return self.async_abort(reason="not_supported")
        self._discovery_info = discovery_info
        self.context["title_placeholders"] = {"name": display_name(discovery_info)}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask the user to confirm the discovered locomotive."""
        assert self._discovery_info is not None
        if user_input is not None:
            return self._async_create_entry_from_info(self._discovery_info)
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={
                "name": display_name(self._discovery_info),
                "address": self._discovery_info.address,
            },
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Let the user pick a locomotive from the ones currently seen."""
        if user_input is not None:
            if user_input.get(CONF_NOT_LISTED):
                return await self.async_step_not_listed()
            return await self._async_create_entry_for(user_input[CONF_ADDRESS])

        if bluetooth.async_scanner_count(self.hass, connectable=True) == 0:
            return self.async_abort(
                reason="no_connectable_adapter",
                description_placeholders={"url": HARDWARE_GUIDE_URL},
            )

        self._discovered = self._async_find_locomotives()
        if not self._discovered:
            self._listen_only = self._async_find_listen_only_locomotive()
            if self._listen_only is not None:
                return await self.async_step_listen_only()
            return await self.async_step_not_listed()

        # Strongest signal first; it is also the preselected choice, so ticking
        # "not listed" does not require picking a locomotive first.
        choices = {
            address: f"{display_name(info)} ({address})"
            for address, info in sorted(
                self._discovered.items(), key=lambda item: item[1].rssi, reverse=True
            )
        }
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS, default=next(iter(choices))): vol.In(choices),
                    vol.Optional(CONF_NOT_LISTED, default=False): BooleanSelector(),
                }
            ),
        )

    async def async_step_listen_only(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Explain that only adapters that cannot connect hear the locomotive."""
        heard = self._listen_only
        assert heard is not None
        return self.async_show_menu(
            step_id="listen_only",
            menu_options=["user", "manual"],
            description_placeholders={
                "name": display_name(heard),
                "adapter": adapter_name(self.hass, heard.source),
                "url": HARDWARE_GUIDE_URL,
            },
        )

    async def async_step_not_listed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer the other ways to add a locomotive."""
        return self.async_show_menu(
            step_id="not_listed",
            menu_options=["user", "pick_device", "manual"],
            description_placeholders={"url": HARDWARE_GUIDE_URL},
        )

    async def async_step_pick_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user pick any Bluetooth device an adapter can connect to."""
        if user_input is not None:
            return await self._async_create_entry_for(user_input[CONF_ADDRESS])

        configured = self._async_current_ids(include_ignore=False)
        devices = sorted(
            (
                info
                for info in bluetooth.async_discovered_service_info(self.hass, connectable=True)
                if info.address not in configured
            ),
            key=lambda info: info.rssi,
            reverse=True,
        )
        if not devices:
            return self.async_abort(reason="no_devices_found")
        self._discovered = {info.address: info for info in devices}
        return self.async_show_form(
            step_id="pick_device",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(
                        {
                            info.address: (
                                f"{local_name(info) or info.address} "
                                f"({info.address}, {info.rssi} dBm)"
                            )
                            for info in devices
                        }
                    )
                }
            ),
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Add a locomotive by its Bluetooth address, even when it is not in range."""
        errors: dict[str, str] = {}
        if user_input is not None:
            address = normalize_address(user_input[CONF_ADDRESS])
            if address is None:
                errors[CONF_ADDRESS] = "invalid_address"
            else:
                await self.async_set_unique_id(address, raise_on_progress=False)
                self._abort_if_unique_id_configured()
                info = bluetooth.async_last_service_info(self.hass, address, connectable=False)
                heard_name = local_name(info) if info is not None else None
                title = (
                    str(user_input.get(CONF_NAME) or "").strip()
                    or heard_name
                    or short_name(address)
                )
                return self.async_create_entry(
                    title=title, data={CONF_ADDRESS: address, CONF_LOCAL_NAME: heard_name}
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_ADDRESS): TextSelector(),
                vol.Optional(CONF_NAME): TextSelector(),
            }
        )
        suggested = user_input
        if suggested is None and self._listen_only is not None:
            suggested = {CONF_ADDRESS: self._listen_only.address}
        return self.async_show_form(
            step_id="manual",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    @callback
    def _async_find_locomotives(self) -> dict[str, BluetoothServiceInfoBleak]:
        """Return the unconfigured locomotives that an adapter able to connect hears."""
        configured = self._async_current_ids(include_ignore=False)
        return {
            info.address: info
            for info in bluetooth.async_discovered_service_info(self.hass, connectable=True)
            if info.address not in configured and is_lionchief(info)
        }

    @callback
    def _async_find_listen_only_locomotive(self) -> BluetoothServiceInfoBleak | None:
        """Return a locomotive that only listen-only adapters hear, if there is one."""
        configured = self._async_current_ids(include_ignore=False)
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=False):
            if (
                info.address not in configured
                and is_lionchief(info)
                and not bluetooth.async_address_present(self.hass, info.address, connectable=True)
            ):
                return info
        return None

    async def _async_create_entry_for(self, address: str) -> ConfigFlowResult:
        """Create the entry for an address picked from ``self._discovered``."""
        await self.async_set_unique_id(address, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        return self._async_create_entry_from_info(self._discovered[address])

    @callback
    def _async_create_entry_from_info(
        self, service_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        return self.async_create_entry(
            title=display_name(service_info),
            data={
                CONF_ADDRESS: service_info.address,
                CONF_LOCAL_NAME: local_name(service_info),
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> LionChiefOptionsFlow:
        """Return the options flow handler."""
        return LionChiefOptionsFlow()


class LionChiefOptionsFlow(OptionsFlow):
    """Handle the options; they are applied without reloading (see ``__init__.py``)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show and store the options."""
        if user_input is not None:
            options = dict(user_input)
            # The advanced section is only a way of showing the fields; the
            # options are stored flat so every module reads them the same way.
            options.update(options.pop(SECTION_ADVANCED, {}))
            options[CONF_IDLE_TIMEOUT] = int(options[CONF_IDLE_TIMEOUT])
            options[CONF_ANNOUNCEMENT_COUNT] = int(options[CONF_ANNOUNCEMENT_COUNT])
            return self.async_create_entry(data=options)

        # The profile in use decides the default number of announcements, so
        # saving the form unchanged never adds or removes entities.
        runtime_data = getattr(self.config_entry, "runtime_data", None)
        profile = runtime_data.profile if runtime_data is not None else DEFAULT_PROFILE
        return self.async_show_form(
            step_id="init",
            data_schema=_options_schema(self.config_entry.options, profile.announcements),
        )


def _options_schema(stored: Mapping[str, Any], announcements: int) -> vol.Schema:
    """Return the options form, filled with the stored values."""
    return vol.Schema(
        {
            vol.Required(
                CONF_IDLE_TIMEOUT,
                default=stored.get(CONF_IDLE_TIMEOUT, DEFAULT_IDLE_TIMEOUT),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=0, max=3600, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="s"
                )
            ),
            vol.Required(
                CONF_ALWAYS_CONNECTED,
                default=stored.get(CONF_ALWAYS_CONNECTED, DEFAULT_ALWAYS_CONNECTED),
            ): BooleanSelector(),
            vol.Required(
                CONF_HORN_PULSE_DURATION,
                default=stored.get(CONF_HORN_PULSE_DURATION, DEFAULT_HORN_PULSE_DURATION),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=0.1, max=10, step=0.1, mode=NumberSelectorMode.BOX, unit_of_measurement="s"
                )
            ),
            vol.Required(
                CONF_LOCOMOTIVE_TYPE,
                default=stored.get(CONF_LOCOMOTIVE_TYPE, LocomotiveType.AUTO),
            ): _dropdown([item.value for item in LocomotiveType], CONF_LOCOMOTIVE_TYPE),
            vol.Required(
                CONF_ANNOUNCEMENT_COUNT,
                default=stored.get(CONF_ANNOUNCEMENT_COUNT, announcements),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_ANNOUNCEMENT_COUNT,
                    max=MAX_ANNOUNCEMENT_COUNT,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_RESUME_SPEED,
                default=stored.get(CONF_RESUME_SPEED, DEFAULT_RESUME_SPEED),
            ): BooleanSelector(),
            vol.Required(SECTION_ADVANCED): section(_advanced_schema(stored), {"collapsed": True}),
        }
    )


def _advanced_schema(stored: Mapping[str, Any]) -> vol.Schema:
    """Return the collapsed "Advanced Bluetooth settings" part of the options form."""
    return vol.Schema(
        {
            vol.Required(
                CONF_SYNC_STATE,
                default=stored.get(CONF_SYNC_STATE, DEFAULT_SYNC_STATE),
            ): BooleanSelector(),
            vol.Required(
                CONF_SEND_DISCONNECT_NOTICE,
                default=stored.get(CONF_SEND_DISCONNECT_NOTICE, DEFAULT_SEND_DISCONNECT_NOTICE),
            ): BooleanSelector(),
            vol.Required(
                CONF_WRITE_MODE,
                default=stored.get(CONF_WRITE_MODE, DEFAULT_WRITE_MODE),
            ): _dropdown([mode.value for mode in WriteMode], CONF_WRITE_MODE),
            vol.Required(
                CONF_CHECKSUM_MODE,
                default=stored.get(CONF_CHECKSUM_MODE, DEFAULT_CHECKSUM_MODE),
            ): _dropdown([mode.value for mode in ChecksumMode], CONF_CHECKSUM_MODE),
        }
    )


def _dropdown(options: list[str], translation_key: str) -> SelectSelector:
    """Return a dropdown whose labels come from ``selector.<translation_key>``."""
    return SelectSelector(
        SelectSelectorConfig(
            options=options, mode=SelectSelectorMode.DROPDOWN, translation_key=translation_key
        )
    )
