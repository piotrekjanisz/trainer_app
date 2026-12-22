"""Bluetooth connection to an FTMS trainer."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Protocol

from bleak import BleakClient, BleakScanner
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from trainer_app import ftms

RESPONSE_TIMEOUT_S = 5.0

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


# Opens a connection; the argument is called if the trainer drops it.
Connector = Callable[[Callable[[], None]], AbstractAsyncContextManager[GattClient]]


class TrainerError(Exception):
    """The trainer can't be used right now; the message says why."""


@dataclass(frozen=True)
class Capabilities:
    """A range is None when the trainer does not accept that kind of target."""

    resistance: ftms.ResistanceRange | None
    power: ftms.PowerRange | None


class Trainer:
    def __init__(self, client: GattClient, capabilities: Capabilities) -> None:
        self._client = client
        self.capabilities = capabilities
        self._responses: asyncio.Queue[ftms.ControlResponse] = asyncio.Queue()
        self._lock = asyncio.Lock()
        self._resistance_encoding: ftms.ResistanceEncoding = "sint16"

    @classmethod
    async def connect(cls, client: GattClient, on_data: Callable[[ftms.IndoorBikeData], None]) -> Trainer:
        features = ftms.TargetFeatures.parse(bytes(await client.read_gatt_char(ftms.FEATURE)))
        capabilities = Capabilities(
            resistance=(
                ftms.ResistanceRange.parse(bytes(await client.read_gatt_char(ftms.SUPPORTED_RESISTANCE_RANGE)))
                if features.resistance
                else None
            ),
            power=(
                ftms.PowerRange.parse(bytes(await client.read_gatt_char(ftms.SUPPORTED_POWER_RANGE)))
                if features.power
                else None
            ),
        )
        trainer = cls(client, capabilities)

        def __on_response(_: BleakGATTCharacteristic, data: bytearray) -> None:
            trainer._responses.put_nowait(ftms.ControlResponse.parse(bytes(data)))

        def __on_data(_: BleakGATTCharacteristic, data: bytearray) -> None:
            on_data(ftms.IndoorBikeData.parse(bytes(data)))

        await client.start_notify(ftms.CONTROL_POINT, __on_response)
        await client.start_notify(ftms.INDOOR_BIKE_DATA, __on_data)
        await trainer._take_control()
        return trainer

    async def set_power(self, power: ftms.PowerRange, watts: int) -> tuple[int, ftms.ResultCode]:
        target = power.clamp(watts)
        return target, await self._send(ftms.SetTargetPower(target))

    async def set_resistance(self, resistance: ftms.ResistanceRange, percent: float) -> tuple[int, ftms.ResultCode]:
        tenths = resistance.tenths_at(percent)
        result = await self._send(ftms.SetTargetResistance(tenths, self._resistance_encoding))
        if result is ftms.ResultCode.INVALID_PARAMETER and self._resistance_encoding == "sint16" and tenths <= 0xFF:
            result = await self._send(ftms.SetTargetResistance(tenths, "uint8"))
            if result is ftms.ResultCode.SUCCESS:
                self._resistance_encoding = "uint8"
        return tenths, result

    async def _take_control(self) -> None:
        result = await self._send(ftms.RequestControl())
        if result is not ftms.ResultCode.SUCCESS:
            raise TrainerError(f"Trainer refused control: {result.name}. Is another app connected to it?")
        # Some trainers only accept targets once started; the ones that don't support it answer NOT_SUPPORTED.
        await self._send(ftms.StartOrResume())

    async def _send(self, command: ftms.Command) -> ftms.ResultCode:
        async with self._lock:
            await self._client.write_gatt_char(ftms.CONTROL_POINT, ftms.encode(command), response=True)
            expected = ftms.opcode(command)
            async with asyncio.timeout(RESPONSE_TIMEOUT_S):
                while True:
                    response = await self._responses.get()
                    if response.request == expected:
                        return response.result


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
    service: str, device: str, name: str | None, address: str | None, on_disconnect: Callable[[], None]
) -> AsyncIterator[GattClient]:
    """Connects to the device at `address`, or else the one `find` finds; `device` says what it is, for messages."""
    target = address or await find(service, name)
    if target is None:
        wanted = device if name is None else f"{device} named like '{name}'"
        raise TrainerError(f"No {wanted} found. Is it awake and not paired to another app?")
    async with BleakClient(target, disconnected_callback=lambda _: on_disconnect()) as client:
        yield client
