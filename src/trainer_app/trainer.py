"""Bluetooth connection to an FTMS trainer."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from bleak.backends.characteristic import BleakGATTCharacteristic

from trainer_app import ftms
from trainer_app.bluetooth import DeviceError, GattClient
from trainer_app.modes import Erg, Free, Mode, Resistance, describe

RESPONSE_TIMEOUT_S = 5.0


class TrainerError(DeviceError):
    """The trainer is there but won't take targets; the message says why."""


@dataclass(frozen=True)
class Rejected:
    """The trainer did not take a target; the reason is for the rider."""

    reason: str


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

    async def apply(self, mode: Mode) -> Mode | Rejected:
        """Sends a target; returns the one the trainer took on, which may be clamped to its range."""
        applied: Mode
        match mode:
            case Free():
                return mode
            case Erg(watts):
                if self.capabilities.power is None:
                    return Rejected("This trainer does not accept power targets (no ERG over FTMS)")
                target, result = await self.set_power(self.capabilities.power, watts)
                applied = Erg(target)
            case Resistance(percent):
                resistance = self.capabilities.resistance
                if resistance is None:
                    return Rejected("This trainer does not accept resistance targets over FTMS")
                tenths, result = await self.set_resistance(resistance, percent)
                applied = Resistance(resistance.percent_of(tenths))
        if result is not ftms.ResultCode.SUCCESS:
            return Rejected(f"Trainer rejected {describe(mode)}: {result.name}")
        return applied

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
