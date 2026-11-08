"""Config and options flows for the Lionel LionChief integration.

Three ways into the config flow:

* ``async_step_bluetooth``: Home Assistant discovered a locomotive through the
  matchers in ``manifest.json``. We set the unique id (the address) and ask the
  user to confirm (``async_step_bluetooth_confirm``); discovery must never
  create an entry silently.
* ``async_step_user``: the user clicked "Add integration". We list the
  locomotives currently seen by any adapter and let them pick one.
* ``LionChiefOptionsFlow``: the options form. Saving reloads the entry so the
  client is rebuilt with the new settings.

No connection is attempted during the flow: the locomotive may be unpowered,
and everything needed (address and name) is in the advertisement.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
import voluptuous as vol

from .const import (
    CONF_ALWAYS_CONNECTED,
    CONF_ANNOUNCEMENT_COUNT,
    CONF_HORN_PULSE_DURATION,
    CONF_IDLE_TIMEOUT,
    CONF_LOCAL_NAME,
    CONF_LOCOMOTIVE_TYPE,
    CONF_RESUME_SPEED,
    DEFAULT_ALWAYS_CONNECTED,
    DEFAULT_HORN_PULSE_DURATION,
    DEFAULT_IDLE_TIMEOUT,
    DEFAULT_RESUME_SPEED,
    DOMAIN,
    MAX_ANNOUNCEMENT_COUNT,
    MIN_ANNOUNCEMENT_COUNT,
)
from .lionchief_ble.const import LOCAL_NAME_PREFIX, SERVICE_UUID
from .profiles import DEFAULT_PROFILE, LocomotiveType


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
    """Return the advertised name, or None when the locomotive did not send one.

    Home Assistant fills ``name`` with the address when no name was advertised.
    """
    name = service_info.name
    if not name or name.upper() == service_info.address.upper():
        return None
    return name


def display_name(service_info: BluetoothServiceInfoBleak) -> str:
    """Return a friendly name for a discovered locomotive."""
    if (name := local_name(service_info)) is not None:
        return name
    return f"LionChief {service_info.address.replace(':', '')[-4:]}"


class LionChiefConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle discovery and manual setup of a locomotive."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise the flow."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered: dict[str, BluetoothServiceInfoBleak] = {}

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
            return self._async_create_entry(self._discovery_info)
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
            address: str = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self._async_create_entry(self._discovered[address])

        configured = self._async_current_ids(include_ignore=False)
        for service_info in async_discovered_service_info(self.hass, connectable=True):
            address = service_info.address
            if (
                address in configured
                or address in self._discovered
                or not is_lionchief(service_info)
            ):
                continue
            self._discovered[address] = service_info

        if not self._discovered:
            return self.async_abort(reason="no_devices_found")

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(
                        {
                            address: f"{display_name(info)} ({address})"
                            for address, info in self._discovered.items()
                        }
                    )
                }
            ),
        )

    @callback
    def _async_create_entry(self, service_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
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


class LionChiefOptionsFlow(OptionsFlowWithReload):
    """Handle the options; the entry is reloaded automatically on save."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show and store the options."""
        if user_input is not None:
            user_input[CONF_IDLE_TIMEOUT] = int(user_input[CONF_IDLE_TIMEOUT])
            user_input[CONF_ANNOUNCEMENT_COUNT] = int(user_input[CONF_ANNOUNCEMENT_COUNT])
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_IDLE_TIMEOUT,
                    default=options.get(CONF_IDLE_TIMEOUT, DEFAULT_IDLE_TIMEOUT),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0,
                        max=3600,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    )
                ),
                vol.Required(
                    CONF_ALWAYS_CONNECTED,
                    default=options.get(CONF_ALWAYS_CONNECTED, DEFAULT_ALWAYS_CONNECTED),
                ): BooleanSelector(),
                vol.Required(
                    CONF_HORN_PULSE_DURATION,
                    default=options.get(CONF_HORN_PULSE_DURATION, DEFAULT_HORN_PULSE_DURATION),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0.1,
                        max=10,
                        step=0.1,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    )
                ),
                vol.Required(
                    CONF_LOCOMOTIVE_TYPE,
                    default=options.get(CONF_LOCOMOTIVE_TYPE, LocomotiveType.AUTO),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=[item.value for item in LocomotiveType],
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key=CONF_LOCOMOTIVE_TYPE,
                    )
                ),
                vol.Required(
                    CONF_ANNOUNCEMENT_COUNT,
                    default=options.get(CONF_ANNOUNCEMENT_COUNT, DEFAULT_PROFILE.announcements),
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
                    default=options.get(CONF_RESUME_SPEED, DEFAULT_RESUME_SPEED),
                ): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
