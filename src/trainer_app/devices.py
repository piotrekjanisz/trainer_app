"""What the app knows about each device: what to call it, how to find it, and its stand-in for the demo.

Adding a device means adding its description here.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from trainer_app import cps, ftms, hrs, power_meter, strap
from trainer_app.bluetooth import Connector, GattClient
from trainer_app.readings import Sample, Source
from trainer_app.simulator import Demo


@dataclass(frozen=True)
class Device:
    label: str  # its row in the Devices pane
    kind: str  # in messages, such as "No heart-rate strap found"
    service: str  # the Bluetooth service to look for
    simulated: Callable[[Demo], Connector]


@dataclass(frozen=True)
class Sensor(Device):
    # Starts passing on the sensor's samples; returns its battery percentage, if it reports one.
    read: Callable[[GattClient, Callable[[Sample], None]], Awaitable[int | None]]


async def _read_heart_rate(client: GattClient, receive: Callable[[Sample], None]) -> int | None:
    return await strap.connect(client, lambda heart_rate: receive(Sample(heart_rate_bpm=heart_rate)))


TRAINER = Device("Trainer", "FTMS trainer", ftms.FTMS_SERVICE, lambda demo: demo.trainer)

SENSORS: dict[Source, Sensor] = {
    Source.HEART_RATE_STRAP: Sensor(
        "Heart rate", "heart-rate strap", hrs.HEART_RATE_SERVICE, lambda demo: demo.strap, _read_heart_rate
    ),
    Source.POWER_METER: Sensor(
        "Power", "power meter", cps.CYCLING_POWER_SERVICE, lambda demo: demo.power_meter, power_meter.connect
    ),
}

DEVICES: dict[Source, Device] = {Source.TRAINER: TRAINER, **SENSORS}
