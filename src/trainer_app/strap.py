"""Bluetooth connection to a heart-rate strap."""

from collections.abc import Callable

from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.exc import BleakError

from trainer_app import hrs
from trainer_app.bluetooth import GattClient

BATTERY_LEVEL = "00002a19-0000-1000-8000-00805f9b34fb"


async def connect(client: GattClient, on_heart_rate: Callable[[int | None], None]) -> int | None:
    """Passes on each heart rate the strap sends; returns its battery percentage, if it reports one."""

    def __on_measurement(_: BleakGATTCharacteristic, data: bytearray) -> None:
        on_heart_rate(hrs.parse_heart_rate(bytes(data)))

    await client.start_notify(hrs.HEART_RATE_MEASUREMENT, __on_measurement)
    try:
        return (await client.read_gatt_char(BATTERY_LEVEL))[0]
    except BleakError:  # no Battery Service
        return None
