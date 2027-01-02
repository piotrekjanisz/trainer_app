"""Fakes and helpers shared by the tests."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from trainer_app.devices import cps, ftms, hrs
from trainer_app.devices.advertisement import Advertisement
from trainer_app.devices.bluetooth import Connector, DeviceNotFound, GattClient
from trainer_app.devices.simulator import SimulatedPowerMeter, SimulatedStrap, SimulatedTrainer
from trainer_app.riding.modes import Mode
from trainer_app.riding.readings import Source
from trainer_app.riding.scaled_workout import ScaledWorkout
from trainer_app.workouts.workout import DEFAULT_RIDE

FREE_RIDE = ScaledWorkout(DEFAULT_RIDE)


class Nearby:
    """Bluetooth for the device picker and the rig: devices around to scan for and connect to by address."""

    def __init__(self, *devices: tuple[Advertisement, Connector]) -> None:
        self._devices = devices
        self.scanning = False
        self.connected: list[tuple[Source, str]] = []

    @asynccontextmanager
    async def scan(self, seen: Callable[[Advertisement], None]) -> AsyncIterator[None]:
        self.scanning = True
        try:
            for advertisement, _ in self._devices:
                seen(advertisement)
            yield
        finally:
            self.scanning = False

    def connect(self, source: Source, address: str) -> Connector:
        @asynccontextmanager
        async def __connect(on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
            self.connected.append((source, address))
            for advertisement, connector in self._devices:
                if advertisement.address == address:
                    async with connector(on_disconnect) as client:
                        yield client
                    return
            raise DeviceNotFound(f"{address} is not around")

        return __connect


def trainer_ad(address: str, name: str) -> Advertisement:
    return Advertisement(address, name, -60, frozenset({ftms.FTMS_SERVICE}))


def strap_ad(address: str, name: str) -> Advertisement:
    return Advertisement(address, name, -55, frozenset({hrs.HEART_RATE_SERVICE}))


def meter_ad(address: str, name: str) -> Advertisement:
    return Advertisement(address, name, -65, frozenset({cps.CYCLING_POWER_SERVICE}))


async def until(condition: Callable[[], bool]) -> None:
    """Waits for `condition` to hold, letting other tasks run; fails after 2 s."""
    async with asyncio.timeout(2):
        while not condition():
            await asyncio.sleep(0.001)


class Recorder:
    """Connects to simulated trainers that send data, recording the targets they were sent and how connections end."""

    def __init__(self, erg: bool = True) -> None:
        self.erg = erg
        self.trainers: list[SimulatedTrainer] = []  # one per connection
        self.closed = 0
        self.drop: Callable[[], None] = lambda: None

    @property
    def opened(self) -> int:
        return len(self.trainers)

    @property
    def trainer(self) -> SimulatedTrainer | None:
        return self.trainers[-1] if self.trainers else None

    @property
    def received(self) -> list[Mode]:
        """Over all connections."""
        return [target for trainer in self.trainers for target in trainer.received]

    @asynccontextmanager
    async def connect(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        self.drop = on_disconnect
        trainer = SimulatedTrainer(erg=self.erg)
        self.trainers.append(trainer)
        riding = asyncio.create_task(trainer.ride())
        try:
            yield trainer
        finally:
            riding.cancel()
            self.closed += 1


class StrapRecorder:
    """Connects to simulated straps that send all the time, and can drop the current one."""

    def __init__(self, heart_rate: int) -> None:
        self.heart_rate = heart_rate
        self.drop: Callable[[], None] = lambda: None
        self.closed = 0

    @asynccontextmanager
    async def connect(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        self.drop = on_disconnect
        strap = SimulatedStrap(heart_rate=lambda: self.heart_rate)
        sending = asyncio.create_task(strap.ride())
        try:
            yield strap
        finally:
            sending.cancel()
            self.closed += 1


class PowerMeterRecorder:
    """Connects to simulated power meters that send all the time, and can drop the current one."""

    def __init__(self, power_w: int, cadence_rpm: float) -> None:
        self.power_w = power_w
        self.cadence_rpm = cadence_rpm
        self.drop: Callable[[], None] = lambda: None
        self.closed = 0

    @asynccontextmanager
    async def connect(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        self.drop = on_disconnect
        power_meter = SimulatedPowerMeter(power=lambda: self.power_w, cadence_rpm=self.cadence_rpm)
        sending = asyncio.create_task(power_meter.ride())
        try:
            yield power_meter
        finally:
            sending.cancel()
            self.closed += 1
