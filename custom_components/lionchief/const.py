"""Constants for the Lionel LionChief integration.

Keys used in config entries, options, services and events live here so every
module spells them the same way. Protocol constants (UUIDs, ranges) live in
``lionchief_ble/const.py`` instead.
"""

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

# Config entry data (entry.data). CONF_ADDRESS from homeassistant.const is the key.
CONF_LOCAL_NAME: Final = "local_name"  # advertised name at the time of setup
CONF_IDENTITY: Final = "identity"  # Device Information strings, stored after first connect

# Config flow only (never stored).
CONF_NOT_LISTED: Final = "not_listed"

# Options (entry.options). Each needs a label and description in strings.json.
CONF_IDLE_TIMEOUT: Final = "idle_timeout"
CONF_ALWAYS_CONNECTED: Final = "always_connected"
CONF_HORN_PULSE_DURATION: Final = "horn_pulse_duration"
CONF_LOCOMOTIVE_TYPE: Final = "locomotive_type"
CONF_ANNOUNCEMENT_COUNT: Final = "announcement_count"
CONF_RESUME_SPEED: Final = "resume_speed"
# Advanced options. The options form shows them in a collapsed section
# (SECTION_ADVANCED); they are stored flat next to the others.
SECTION_ADVANCED: Final = "advanced"
CONF_SYNC_STATE: Final = "sync_state"
CONF_SEND_DISCONNECT_NOTICE: Final = "send_disconnect_notice"
CONF_WRITE_MODE: Final = "write_mode"
CONF_CHECKSUM_MODE: Final = "checksum_mode"

DEFAULT_IDLE_TIMEOUT: Final = 120
DEFAULT_ALWAYS_CONNECTED: Final = False
DEFAULT_HORN_PULSE_DURATION: Final = 1.0
DEFAULT_RESUME_SPEED: Final = False
DEFAULT_SYNC_STATE: Final = True
DEFAULT_SEND_DISCONNECT_NOTICE: Final = True
DEFAULT_WRITE_MODE: Final = "auto"  # lionchief_ble.WriteMode
DEFAULT_CHECKSUM_MODE: Final = "standard"  # lionchief_ble.ChecksumMode
MIN_ANNOUNCEMENT_COUNT: Final = 0
MAX_ANNOUNCEMENT_COUNT: Final = 8

# Repair issues (translations under "issues" in strings.json). The issue id is
# "<key>_<entry id>" so every locomotive has its own.
ISSUE_UNSUPPORTED_DEVICE: Final = "unsupported_device"
ISSUE_NO_CONNECTABLE_ADAPTER: Final = "no_connectable_adapter"

# Links shown in the config flow and in repair issues.
REPOSITORY_URL: Final = "https://github.com/Michael-Civitillo/lionel-ha"
COMPATIBILITY_REPORT_URL: Final = f"{REPOSITORY_URL}/issues/new?template=compatibility_report.yml"
HARDWARE_GUIDE_URL: Final = f"{REPOSITORY_URL}/blob/main/docs/hardware.md"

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
