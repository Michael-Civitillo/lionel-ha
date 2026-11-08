"""Constants for the Lionel LionChief integration."""

from __future__ import annotations

from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "lionchief"
MANUFACTURER: Final = "Lionel"

PLATFORMS: Final = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

# Config entry data
CONF_LOCAL_NAME: Final = "local_name"
CONF_IDENTITY: Final = "identity"

# Options
CONF_IDLE_TIMEOUT: Final = "idle_timeout"
CONF_ALWAYS_CONNECTED: Final = "always_connected"
CONF_HORN_PULSE_DURATION: Final = "horn_pulse_duration"
CONF_LOCOMOTIVE_TYPE: Final = "locomotive_type"
CONF_ANNOUNCEMENT_COUNT: Final = "announcement_count"
CONF_RESUME_SPEED: Final = "resume_speed"
CONF_CUSTOM_COMMANDS: Final = "custom_commands"
CONF_CUSTOM_COMMAND_NAME: Final = "name"
CONF_CUSTOM_COMMAND_PAYLOAD: Final = "payload"

DEFAULT_IDLE_TIMEOUT: Final = 120
DEFAULT_ALWAYS_CONNECTED: Final = False
DEFAULT_HORN_PULSE_DURATION: Final = 1.0
DEFAULT_RESUME_SPEED: Final = False
MIN_ANNOUNCEMENT_COUNT: Final = 0
MAX_ANNOUNCEMENT_COUNT: Final = 8

# Services
SERVICE_HORN: Final = "horn"
SERVICE_ANNOUNCE: Final = "announce"
SERVICE_SEND_COMMAND: Final = "send_command"
ATTR_DURATION: Final = "duration"
ATTR_INDEX: Final = "index"
ATTR_COMMAND: Final = "command"
ATTR_DATA: Final = "data"

# Events
EVENT_FRAME: Final = f"{DOMAIN}_frame"
ATTR_ADDRESS: Final = "address"
ATTR_FRAME: Final = "frame"
ATTR_OPCODE: Final = "opcode"
ATTR_PARSED: Final = "parsed"
ATTR_DEVICE_ID: Final = "device_id"
