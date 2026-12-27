"""The device picker's rows: what a scan has seen, and the device in use or remembered, for one kind of device.

No Bluetooth or screen here.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from trainer_app.remembered import KnownDevice


@dataclass(frozen=True)
class Advertisement:
    """A device a scan has seen."""

    address: str  # on macOS, CoreBluetooth's per-machine UUID
    name: str
    rssi: int  # signal strength, in dBm
    services: frozenset[str]


@dataclass(frozen=True)
class Row:
    device: KnownDevice | None  # None: no device of this kind (sensors only)
    note: str


def section(
    service: str, sensor: bool, current: KnownDevice | None, connected: bool, seen: Sequence[Advertisement]
) -> list[Row]:
    """The rows for the kind of device offering `service`; a sensor's end with None.

    `current` is the device in use or remembered for that kind, and `connected` whether it is in use.
    """
    rows = [] if current is None else [Row(current, "in use" if connected else "remembered, looking")]
    rows += [
        Row(KnownDevice(ad.address, ad.name), f"{ad.rssi} dBm")
        for ad in seen
        if service in ad.services and (current is None or ad.address != current.address)
    ]
    if sensor:
        rows.append(Row(None, ""))
    return rows
