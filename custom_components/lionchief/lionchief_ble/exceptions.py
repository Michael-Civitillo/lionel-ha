"""Exceptions raised by the LionChief BLE client."""

from __future__ import annotations


class LionChiefError(Exception):
    """Base class for LionChief errors."""


class CharacteristicMissingError(LionChiefError):
    """The connected device does not expose the LionChief command characteristic."""


class NotConnectedError(LionChiefError):
    """A write was attempted without an active connection."""


class ClientStoppedError(LionChiefError):
    """The client was stopped and can no longer be used."""
