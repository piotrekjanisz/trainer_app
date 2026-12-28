"""A pretend trainer and sensors, for trying the app without a bike."""

import asyncio
import random
import struct
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import cast

from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.exc import BleakError

from trainer_app import cps, ftms, hrs
from trainer_app.bluetooth import BATTERY_LEVEL, GattClient, NotifyCallback
from trainer_app.modes import Erg, Mode, Resistance

DATA_PERIOD_S = 0.5
MAX_RESISTANCE_TENTHS = 200
MAX_POWER_W = 900
# How far the demo trainer reads above the demo power meter: it drifts as the trainer warms up, then stays put.
BIAS_COLD = 0.02
BIAS_WARM = 0.06
WARM_UP_S = 15 * 60

_CHARACTERISTICS = {
    ftms.FEATURE: struct.pack("<II", 0, 1 << 2 | 1 << 3),
    ftms.SUPPORTED_RESISTANCE_RANGE: struct.pack("<hhH", 0, MAX_RESISTANCE_TENTHS, 1),
    ftms.SUPPORTED_POWER_RANGE: struct.pack("<hhH", 0, MAX_POWER_W, 1),
}
_RESISTANCE_RANGE = ftms.ResistanceRange.parse(_CHARACTERISTICS[ftms.SUPPORTED_RESISTANCE_RANGE])
# Speed (present when bit 0 is clear), cadence, power and heart rate.
_DATA_FLAGS = 1 << 2 | 1 << 6 | 1 << 9


class SimulatedTrainer:
    name = "Simulated trainer"
    address = "00:00:00:00:00:00"

    def __init__(self, erg: bool = True) -> None:
        """Without `erg`, it takes resistance targets only."""
        self._characteristics = dict(_CHARACTERISTICS)
        if not erg:
            self._characteristics[ftms.FEATURE] = struct.pack("<II", 0, 1 << 2)
        self._callbacks: dict[str, NotifyCallback] = {}
        self._target_w = 120.0
        self._power_w = 0.0
        self.received: list[Mode] = []  # the targets it was sent, in the rider's terms

    async def read_gatt_char(self, char_specifier: str) -> bytearray:
        return bytearray(self._characteristics[char_specifier])

    async def write_gatt_char(self, char_specifier: str, data: bytes, response: bool) -> None:
        if data[0] == ftms.OpCode.SET_TARGET_POWER:
            (watts,) = struct.unpack_from("<h", data, 1)
            self._target_w = watts
            self.received.append(Erg(watts))
        elif data[0] == ftms.OpCode.SET_TARGET_RESISTANCE:
            (tenths,) = struct.unpack_from("<h" if len(data) == 3 else "<B", data, 1)
            self._target_w = 60 + 400 * tenths / MAX_RESISTANCE_TENTHS
            self.received.append(Resistance(_RESISTANCE_RANGE.percent_of(tenths)))
        self._notify(ftms.CONTROL_POINT, bytes([ftms.OpCode.RESPONSE, data[0], ftms.ResultCode.SUCCESS]))

    async def start_notify(self, char_specifier: str, callback: NotifyCallback) -> None:
        self._callbacks[char_specifier] = callback

    async def ride(self) -> None:
        while True:
            await asyncio.sleep(DATA_PERIOD_S)
            if ftms.INDOOR_BIKE_DATA in self._callbacks:
                self._notify(ftms.INDOOR_BIKE_DATA, self._sample())

    @property
    def power_w(self) -> float:
        return self._power_w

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


class SimulatedStrap:
    name = "Simulated strap"
    address = "00:00:00:00:00:01"

    def __init__(self, heart_rate: Callable[[], int] = lambda: 120, battery_percent: int | None = 85) -> None:
        self._heart_rate = heart_rate
        self._battery_percent = battery_percent
        self._callbacks: dict[str, NotifyCallback] = {}

    async def read_gatt_char(self, char_specifier: str) -> bytearray:
        if char_specifier != BATTERY_LEVEL or self._battery_percent is None:
            raise BleakError(f"Characteristic {char_specifier} was not found")
        return bytearray([self._battery_percent])

    async def write_gatt_char(self, char_specifier: str, data: bytes, response: bool) -> None:
        raise BleakError("A heart-rate strap takes no writes")

    async def start_notify(self, char_specifier: str, callback: NotifyCallback) -> None:
        self._callbacks[char_specifier] = callback

    async def ride(self) -> None:
        while True:
            await asyncio.sleep(DATA_PERIOD_S)
            if hrs.HEART_RATE_MEASUREMENT in self._callbacks:
                await self.send()

    async def send(self) -> None:
        """Sends one measurement, with skin contact."""
        data = bytes([0b110, self._heart_rate()])
        self._callbacks[hrs.HEART_RATE_MEASUREMENT](cast(BleakGATTCharacteristic, None), bytearray(data))


class SimulatedPowerMeter:
    name = "Simulated power meter"
    address = "00:00:00:00:00:02"

    def __init__(
        self, power: Callable[[], int] = lambda: 200, cadence_rpm: float = 88, battery_percent: int | None = 70
    ) -> None:
        self._power = power
        self._cadence_rpm = cadence_rpm
        self._battery_percent = battery_percent
        self._callbacks: dict[str, NotifyCallback] = {}
        self._elapsed_s = 0.0
        self._revolutions = 0.0

    async def read_gatt_char(self, char_specifier: str) -> bytearray:
        if char_specifier != BATTERY_LEVEL or self._battery_percent is None:
            raise BleakError(f"Characteristic {char_specifier} was not found")
        return bytearray([self._battery_percent])

    async def write_gatt_char(self, char_specifier: str, data: bytes, response: bool) -> None:
        raise BleakError("This power meter takes no writes")

    async def start_notify(self, char_specifier: str, callback: NotifyCallback) -> None:
        self._callbacks[char_specifier] = callback

    async def ride(self) -> None:
        while True:
            await asyncio.sleep(DATA_PERIOD_S)
            if cps.CYCLING_POWER_MEASUREMENT in self._callbacks:
                self.send(DATA_PERIOD_S)

    def send(self, elapsed_s: float) -> None:
        """Pedals on for `elapsed_s`, then sends one measurement with crank revolution data."""
        self._elapsed_s += elapsed_s
        self._revolutions += self._cadence_rpm / 60 * elapsed_s
        whole = int(self._revolutions)
        last_revolution_s = self._elapsed_s - (self._revolutions - whole) * 60 / self._cadence_rpm
        data = struct.pack(
            "<HhHH",
            cps.CRANK_REVOLUTION_DATA_PRESENT,
            self._power(),
            whole % 65536,
            round(last_revolution_s * 1024) % 65536,
        )
        self._callbacks[cps.CYCLING_POWER_MEASUREMENT](cast(BleakGATTCharacteristic, None), bytearray(data))


class Demo:
    """Simulated devices sharing one pretend rider, whose heart rate and pedal power follow the trainer's power."""

    def __init__(self) -> None:
        self._trainer: SimulatedTrainer | None = None
        self._started = time.monotonic()

    @asynccontextmanager
    async def trainer(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        self._trainer = SimulatedTrainer()
        riding = asyncio.create_task(self._trainer.ride())
        try:
            yield self._trainer
        finally:
            riding.cancel()

    @asynccontextmanager
    async def strap(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        strap = SimulatedStrap(heart_rate=self._heart_rate)
        sending = asyncio.create_task(strap.ride())
        try:
            yield strap
        finally:
            sending.cancel()

    @asynccontextmanager
    async def power_meter(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        power_meter = SimulatedPowerMeter(power=self._power_at_the_pedals, cadence_rpm=88)
        sending = asyncio.create_task(power_meter.ride())
        try:
            yield power_meter
        finally:
            sending.cancel()

    def _power_at_the_pedals(self) -> int:
        power = 0.0 if self._trainer is None else self._trainer.power_w
        warmth = min(1.0, (time.monotonic() - self._started) / WARM_UP_S)
        bias = BIAS_COLD + (BIAS_WARM - BIAS_COLD) * warmth
        return max(0, round(power / (1 + bias) + random.gauss(0, 3)))  # BIAS_COLD to BIAS_WARM below the trainer

    def _heart_rate(self) -> int:
        power = 0.0 if self._trainer is None else self._trainer.power_w
        return min(190, 95 + round(power) // 4)  # a little off the trainer's own, to tell them apart
