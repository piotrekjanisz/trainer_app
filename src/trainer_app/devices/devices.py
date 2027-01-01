"""What the app knows about each device: what to call it, how to find it, and its stand-in for the demo.

Adding a device means adding its description here.
"""

from collections.abc import Callable
from dataclasses import dataclass

from trainer_app.devices import cps, ftms, hrs, sensors
from trainer_app.devices.bluetooth import Connector
from trainer_app.devices.simulator import Demo
from trainer_app.riding.readings import Source


@dataclass(frozen=True)
class Device:
    label: str  # on screen
    kind: str  # in messages, such as "No heart-rate strap found"
    service: str  # the Bluetooth service to look for
    simulated: Callable[[Demo], Connector]


@dataclass(frozen=True)
class Sensor(Device):
    start: sensors.Start


TRAINER = Device("Trainer", "FTMS trainer", ftms.FTMS_SERVICE, lambda demo: demo.trainer)

SENSORS: dict[Source, Sensor] = {
    Source.HEART_RATE_STRAP: Sensor(
        "Heart rate", "heart-rate strap", hrs.HEART_RATE_SERVICE, lambda demo: demo.strap, sensors.start_heart_rate
    ),
    Source.POWER_METER: Sensor(
        "Power meter",
        "power meter",
        cps.CYCLING_POWER_SERVICE,
        lambda demo: demo.power_meter,
        sensors.start_power_meter,
    ),
}

DEVICES: dict[Source, Device] = {Source.TRAINER: TRAINER, **SENSORS}
