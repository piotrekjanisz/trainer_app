"""The device picker's rows, for each kind of device: what a scan has seen, and the device in use or remembered.

It only reads what a scan has seen: no scanning or screen here.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from trainer_app.devices.advertisement import Advertisement
from trainer_app.devices.devices import DEVICES, SENSORS, Device
from trainer_app.devices.link import Connected, Status
from trainer_app.devices.remembered import KnownDevice
from trainer_app.riding.readings import Source


@dataclass(frozen=True)
class Row:
    device: KnownDevice | None  # None: no device of this kind (sensors only)
    note: str
    chosen: bool = False  # what the rider has for this kind now


@dataclass(frozen=True)
class Pick:
    """A row's device, for its kind."""

    source: Source
    device: KnownDevice | None


@dataclass(frozen=True)
class Section:
    """One kind of device: the one in use or remembered comes first, and a sensor's rows end with None."""

    source: Source
    label: str
    rows: list[Row]


def sections(
    seen: Sequence[Advertisement], chosen: Mapping[Source, KnownDevice], statuses: Mapping[Source, Status]
) -> list[Section]:
    """`chosen` are the devices in use or remembered, and `statuses` say which of them are in use."""
    return [
        Section(source, device.label, _rows(source, device, seen, chosen.get(source), statuses.get(source)))
        for source, device in DEVICES.items()
    ]


def _rows(
    source: Source, kind: Device, seen: Sequence[Advertisement], current: KnownDevice | None, status: Status | None
) -> list[Row]:
    rows = (
        []
        if current is None
        else [Row(current, "in use" if isinstance(status, Connected) else "remembered, looking", chosen=True)]
    )
    rows += [
        Row(KnownDevice(ad.address, ad.name), f"{ad.rssi} dBm")
        for ad in seen
        if kind.service in ad.services and (current is None or ad.address != current.address)
    ]
    if source in SENSORS:
        rows.append(Row(None, "", chosen=current is None))
    return rows
