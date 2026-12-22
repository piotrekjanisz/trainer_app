"""Finding and connecting to Bluetooth LE devices, whatever they are."""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Protocol

from bleak import BleakClient, BleakScanner
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

BATTERY_LEVEL = "00002a19-0000-1000-8000-00805f9b34fb"  # the Battery Service's, which sensors may offer

NotifyCallback = Callable[[BleakGATTCharacteristic, bytearray], None]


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
    """No device of the wanted kind is around; the message says which."""


async def find(service: str, name: str | None, timeout_s: float = 15.0) -> BLEDevice | None:
    """The first device whose name contains `name`, or without one, the first advertising `service`."""

    def __matches(device: BLEDevice, advertisement: AdvertisementData) -> bool:
        if name is None:
            return service in advertisement.service_uuids
        advertised = advertisement.local_name or device.name or ""
        return name.lower() in advertised.lower()

    return await BleakScanner.find_device_by_filter(__matches, timeout=timeout_s)


@asynccontextmanager
async def connect_bluetooth(
    service: str, kind: str, name: str | None, address: str | None, on_disconnect: Callable[[], None]
) -> AsyncIterator[GattClient]:
    """Connects to the device at `address`, or else the one `find` finds; `kind` says what it is, for messages."""
    target = address or await find(service, name)
    if target is None:
        wanted = kind if name is None else f"{kind} named like '{name}'"
        raise DeviceNotFound(f"No {wanted} found. Is it awake and not paired to another app?")
    async with BleakClient(target, disconnected_callback=lambda _: on_disconnect()) as client:
        yield client
