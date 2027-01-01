"""Using a sensor: its data as samples, and its battery for the screen."""

import asyncio
import time
from collections.abc import Awaitable, Callable

from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.exc import BleakError

from trainer_app.devices import cps, hrs
from trainer_app.devices.bluetooth import BATTERY_LEVEL, GattClient
from trainer_app.devices.link import Session
from trainer_app.riding.readings import Sample

# Starts passing on a sensor's data as samples; the clock is for data timed on arrival.
Start = Callable[[GattClient, Callable[[Sample], None], Callable[[], float]], Awaitable[None]]


async def start_heart_rate(client: GattClient, on_sample: Callable[[Sample], None], now: Callable[[], float]) -> None:
    def __on_measurement(_: BleakGATTCharacteristic, data: bytearray) -> None:
        on_sample(Sample(heart_rate_bpm=hrs.parse_heart_rate(bytes(data))))

    await client.start_notify(hrs.HEART_RATE_MEASUREMENT, __on_measurement)


async def start_power_meter(client: GattClient, on_sample: Callable[[Sample], None], now: Callable[[], float]) -> None:
    """The power, and the cadence when the power meter sends crank data."""
    cadence = cps.Cadence()

    def __on_measurement(_: BleakGATTCharacteristic, data: bytearray) -> None:
        measurement = cps.parse_measurement(bytes(data))
        if measurement.crank is None:
            on_sample(Sample(power_w=measurement.power_w))
            return
        at = now()
        rpm = cadence.update(measurement.crank, at)
        on_sample(Sample(power_w=measurement.power_w, cadence_rpm=rpm, cadence_age_s=cadence.age_s(at)))

    await client.start_notify(cps.CYCLING_POWER_MEASUREMENT, __on_measurement)


def session(start: Start, on_sample: Callable[[Sample], None], now: Callable[[], float] = time.monotonic) -> Session:
    """A link.Session for a sensor: starts it, shows its battery if it reports one, then waits until cancelled."""

    async def __use(client: GattClient, describe_device: Callable[[str], None]) -> None:
        await start(client, on_sample, now)
        try:
            battery = (await client.read_gatt_char(BATTERY_LEVEL))[0]
        except BleakError:  # no Battery Service
            pass
        else:
            describe_device(f"battery {battery}%")
        await asyncio.Event().wait()

    return __use
