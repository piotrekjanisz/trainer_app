"""What a scan sees, without how it looks: no Bluetooth here."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass


@dataclass(frozen=True)
class Advertisement:
    """A device a scan has seen."""

    address: str  # on macOS, CoreBluetooth's per-machine UUID
    name: str
    rssi: int  # signal strength, in dBm
    services: frozenset[str]


# Passes on each advertisement seen, while it is entered.
Scan = Callable[[Callable[[Advertisement], None]], AbstractAsyncContextManager[None]]
