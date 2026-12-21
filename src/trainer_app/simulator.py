"""A pretend trainer, for trying the app without a bike."""

import asyncio
import random
import struct
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import cast

from bleak.backends.characteristic import BleakGATTCharacteristic

from trainer_app import ftms
from trainer_app.trainer import GattClient, NotifyCallback

DATA_PERIOD_S = 0.5
MAX_RESISTANCE_TENTHS = 200
MAX_POWER_W = 900

_CHARACTERISTICS = {
    ftms.FEATURE: struct.pack("<II", 0, 1 << 2 | 1 << 3),
    ftms.SUPPORTED_RESISTANCE_RANGE: struct.pack("<hhH", 0, MAX_RESISTANCE_TENTHS, 1),
    ftms.SUPPORTED_POWER_RANGE: struct.pack("<hhH", 0, MAX_POWER_W, 1),
}
# Speed (present when bit 0 is clear), cadence, power and heart rate.
_DATA_FLAGS = 1 << 2 | 1 << 6 | 1 << 9


class SimulatedTrainer:
    name = "Simulated trainer"
    address = "00:00:00:00:00:00"

    def __init__(self) -> None:
        self._callbacks: dict[str, NotifyCallback] = {}
        self._target_w = 120.0
        self._power_w = 0.0

    async def read_gatt_char(self, char_specifier: str) -> bytearray:
        return bytearray(_CHARACTERISTICS[char_specifier])

    async def write_gatt_char(self, char_specifier: str, data: bytes, response: bool) -> None:
        if data[0] == ftms.OpCode.SET_TARGET_POWER:
            (self._target_w,) = struct.unpack_from("<h", data, 1)
        elif data[0] == ftms.OpCode.SET_TARGET_RESISTANCE:
            (tenths,) = struct.unpack_from("<h", data, 1)
            self._target_w = 60 + 400 * tenths / MAX_RESISTANCE_TENTHS
        self._notify(ftms.CONTROL_POINT, bytes([ftms.OpCode.RESPONSE, data[0], ftms.ResultCode.SUCCESS]))

    async def start_notify(self, char_specifier: str, callback: NotifyCallback) -> None:
        self._callbacks[char_specifier] = callback

    async def ride(self) -> None:
        while True:
            await asyncio.sleep(DATA_PERIOD_S)
            if ftms.INDOOR_BIKE_DATA in self._callbacks:
                self._notify(ftms.INDOOR_BIKE_DATA, self._sample())

    def _sample(self) -> bytes:
        self._power_w += (self._target_w - self._power_w) * 0.3
        power = max(0, round(self._power_w + random.gauss(0, 4)))
        cadence = random.gauss(88, 1)
        speed = 12 * power ** (1 / 3) / 2
        heart_rate = min(190, 90 + power // 4)
        return struct.pack("<HHHhB", _DATA_FLAGS, round(speed * 100), round(cadence * 2), power, heart_rate)

    def _notify(self, characteristic: str, data: bytes) -> None:
        # The app ignores which characteristic object a notification came from.
        self._callbacks[characteristic](cast(BleakGATTCharacteristic, None), bytearray(data))


@asynccontextmanager
async def connect_simulated(on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
    trainer = SimulatedTrainer()
    riding = asyncio.create_task(trainer.ride())
    try:
        yield trainer
    finally:
        riding.cancel()
