"""Finding and connecting to Bluetooth LE devices, whatever they are."""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Protocol

from bleak import BleakClient, BleakScanner
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bleak.exc import BleakDeviceNotFoundError

BATTERY_LEVEL = "00002a19-0000-1000-8000-00805f9b34fb"  # the Battery Service's, which sensors may offer

NotifyCallback = Callable[[BleakGATTCharacteristic, bytearray], None]


@dataclass(frozen=True)
class Advertisement:
    """A device a scan has seen."""

    address: str  # on macOS, CoreBluetooth's per-machine UUID
    name: str
    rssi: int  # signal strength, in dBm
    services: frozenset[str]


# Passes on each advertisement seen, while it is entered.
Scan = Callable[[Callable[[Advertisement], None]], AbstractAsyncContextManager[None]]


class GattClient(Protocol):
    """The part of BleakClient the app uses."""

    @property
    def name(self) -> str: ...

    @property
    def address(self) -> str: ...

    async def read_gatt_char(self, char_specifier: str) -> bytearray: ...

    async def write_gatt_char(self, char_specifier: str, data: bytes, response: bool) -> None: ...

    async def start_notify(self, char_specifier: str, callback: NotifyCallback) -> None: ...


# Opens a connection; the argument is called if the device drops it.
Connector = Callable[[Callable[[], None]], AbstractAsyncContextManager[GattClient]]


class DeviceError(Exception):
    """The device can't be used right now; the message says why."""


class DeviceNotFound(DeviceError):
    """The wanted device is not around; the message says so."""


@asynccontextmanager
async def scan(seen: Callable[[Advertisement], None]) -> AsyncIterator[None]:
    """Passes on every advertisement heard while it is entered."""

    def __detected(device: BLEDevice, advertisement: AdvertisementData) -> None:
        name = advertisement.local_name or device.name or device.address
        seen(Advertisement(device.address, name, advertisement.rssi, frozenset(advertisement.service_uuids)))

    async with BleakScanner(detection_callback=__detected):
        yield


@asynccontextmanager
async def connect_bluetooth(address: str, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
    """Connects to the device at `address`, never to another one."""
    try:
        client = BleakClient(address, disconnected_callback=lambda _: on_disconnect())
        await client.connect()
    except BleakDeviceNotFoundError:
        raise DeviceNotFound("Not found. Is it awake and not paired to another app?") from None
    try:
        yield client
    finally:
        await client.disconnect()
