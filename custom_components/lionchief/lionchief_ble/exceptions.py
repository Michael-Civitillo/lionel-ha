"""Exceptions raised by the LionChief BLE client."""

from __future__ import annotations

from bleak.exc import BleakError


class LionChiefError(Exception):
    """Base class for LionChief errors."""


class CharacteristicMissingError(LionChiefError):
    """The connected device does not expose the LionChief command characteristic.

    Either it is not a LionChief locomotive, or it is a model that speaks a
    dialect this library does not know yet.
    """


class NotConnectedError(LionChiefError, BleakError):
    """A write was attempted without an active connection.

    Also a ``BleakError`` so the connection retry logic treats it like any
    other lost link and reconnects.
    """


class ClientStoppedError(LionChiefError):
    """The client was stopped and can no longer be used."""
