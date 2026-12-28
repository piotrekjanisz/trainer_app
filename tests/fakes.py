"""Fakes and helpers shared by the tests."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from trainer_app import cps, ftms, hrs
from trainer_app.bluetooth import Connector, DeviceNotFound, GattClient
from trainer_app.picker import Advertisement
from trainer_app.readings import Source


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
