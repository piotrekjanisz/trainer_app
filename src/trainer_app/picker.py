"""The device picker's rows: what a scan has seen, and the device in use or remembered, for each kind of device.

No Bluetooth or screen here.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path

from trainer_app.bluetooth import Advertisement, Connector
from trainer_app.devices import DEVICES
from trainer_app.readings import Source
from trainer_app.remembered import KnownDevice

# Passes on each advertisement seen, while it is entered.
Scan = Callable[[Callable[[Advertisement], None]], AbstractAsyncContextManager[None]]


@dataclass(frozen=True)
class Choosing:
    """Devices chosen in the picker and remembered between runs, rather than given up front."""

    remembered: Path  # the file they are remembered in
    connect: Callable[[Source, str], Connector]  # to the device of this kind at this address
    scan: Scan


@dataclass(frozen=True)
class Row:
    device: KnownDevice | None  # None: no device of this kind (sensors only)
    note: str


def section(source: Source, current: KnownDevice | None, connected: bool, seen: Sequence[Advertisement]) -> list[Row]:
    """`current` is the device in use or remembered for `source`, and `connected` whether it is in use."""
    service = DEVICES[source].service
    rows = [] if current is None else [Row(current, "in use" if connected else "remembered, looking")]
    rows += [
        Row(KnownDevice(ad.address, ad.name), f"{ad.rssi} dBm")
        for ad in seen
        if service in ad.services and (current is None or ad.address != current.address)
    ]
    if source is not Source.TRAINER:
        rows.append(Row(None, ""))
    return rows
