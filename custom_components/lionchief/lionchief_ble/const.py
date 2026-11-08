"""Constants for the Lionel LionChief Bluetooth LE protocol.

Sources (all independently reverse engineered, all agree on these values):
Property404/lionchief-controller, thetestgame/pyLionChief, jasper-186/lionchief,
pedasmith/BluetoothDeviceController, iamjoshk ESPHome reference.
"""

from __future__ import annotations

from typing import Final

# GATT service advertised by every LionChief locomotive seen so far.
SERVICE_UUID: Final = "e20a39f4-73f5-4bc4-a12f-17d1ad07a961"
# Commands are written here ("LionelCommand").
COMMAND_CHAR_UUID: Final = "08590f7e-db05-467e-8757-72f6faeb13d4"
# Status frames are notified here ("LionelData").
STATUS_CHAR_UUID: Final = "08590f7e-db05-467e-8757-72f6faeb14d3"

# Standard Bluetooth SIG Device Information service and characteristics.
DEVICE_INFORMATION_SERVICE_UUID: Final = "0000180a-0000-1000-8000-00805f9b34fb"
CHAR_MODEL_NUMBER_UUID: Final = "00002a24-0000-1000-8000-00805f9b34fb"
CHAR_SERIAL_NUMBER_UUID: Final = "00002a25-0000-1000-8000-00805f9b34fb"
CHAR_FIRMWARE_REVISION_UUID: Final = "00002a26-0000-1000-8000-00805f9b34fb"
CHAR_HARDWARE_REVISION_UUID: Final = "00002a27-0000-1000-8000-00805f9b34fb"
CHAR_SOFTWARE_REVISION_UUID: Final = "00002a28-0000-1000-8000-00805f9b34fb"
CHAR_MANUFACTURER_NAME_UUID: Final = "00002a29-0000-1000-8000-00805f9b34fb"

# Locomotives advertise names such as "LC-0-1-0429-754D".
LOCAL_NAME_PREFIX: Final = "LC-"

# Every frame starts with this byte and ends with a checksum byte.
FRAME_HEADER: Final = 0x00

SPEED_MIN: Final = 0
SPEED_MAX: Final = 31
MASTER_VOLUME_MIN: Final = 0
MASTER_VOLUME_MAX: Final = 7
SOUND_VOLUME_MIN: Final = 0
SOUND_VOLUME_MAX: Final = 15
PITCH_MIN: Final = -2
PITCH_MAX: Final = 2
ANNOUNCEMENT_RANDOM: Final = 0
ANNOUNCEMENT_MAX: Final = 8

# Every captured pitch command carried this volume byte; it is used when the
# current volume of a sound channel is unknown.
DEFAULT_PITCH_VOLUME: Final = 0x0E

DEFAULT_IDLE_TIMEOUT: Final = 120.0
DEFAULT_HORN_PULSE: Final = 1.0
FRAME_HISTORY_SIZE: Final = 20
