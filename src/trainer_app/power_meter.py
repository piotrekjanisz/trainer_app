"""Bluetooth connection to a power meter."""

import time
from collections.abc import Callable

from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.exc import BleakError

from trainer_app import cps
from trainer_app.bluetooth import GattClient
from trainer_app.readings import Sample
from trainer_app.strap import BATTERY_LEVEL


async def connect(client: GattClient, receive: Callable[[Sample], None]) -> int | None:
    """Passes on the power, and the cadence when it has crank data; returns its battery percentage, if it reports one."""
    cadence = cps.Cadence()

    def __on_measurement(_: BleakGATTCharacteristic, data: bytearray) -> None:
        measurement = cps.parse_measurement(bytes(data))
        rpm = None if measurement.crank is None else cadence.update(measurement.crank, time.monotonic())
        receive(Sample(power_w=measurement.power_w, cadence_rpm=rpm))

    await client.start_notify(cps.CYCLING_POWER_MEASUREMENT, __on_measurement)
    try:
        return (await client.read_gatt_char(BATTERY_LEVEL))[0]
    except BleakError:  # no Battery Service
        return None
