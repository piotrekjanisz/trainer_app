"""Bluetooth Fitness Machine Service (FTMS): typed commands, responses and data."""

import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import Literal

FTMS_SERVICE = "00001826-0000-1000-8000-00805f9b34fb"
FEATURE = "00002acc-0000-1000-8000-00805f9b34fb"
INDOOR_BIKE_DATA = "00002ad2-0000-1000-8000-00805f9b34fb"
SUPPORTED_RESISTANCE_RANGE = "00002ad6-0000-1000-8000-00805f9b34fb"
SUPPORTED_POWER_RANGE = "00002ad8-0000-1000-8000-00805f9b34fb"
CONTROL_POINT = "00002ad9-0000-1000-8000-00805f9b34fb"


class OpCode(IntEnum):
    REQUEST_CONTROL = 0x00
    RESET = 0x01
    SET_TARGET_RESISTANCE = 0x04
    SET_TARGET_POWER = 0x05
    START_OR_RESUME = 0x07
    RESPONSE = 0x80


class ResultCode(IntEnum):
    SUCCESS = 0x01
    NOT_SUPPORTED = 0x02
    INVALID_PARAMETER = 0x03
    FAILED = 0x04
    CONTROL_NOT_PERMITTED = 0x05


# FTMS 1.0 declares the resistance parameter UINT8 while the supported range is SINT16; trainers differ.
ResistanceEncoding = Literal["sint16", "uint8"]


@dataclass(frozen=True)
class RequestControl:
    pass


@dataclass(frozen=True)
class StartOrResume:
    pass


@dataclass(frozen=True)
class SetTargetPower:
    watts: int


@dataclass(frozen=True)
class SetTargetResistance:
    tenths: int
    encoding: ResistanceEncoding


Command = RequestControl | StartOrResume | SetTargetPower | SetTargetResistance


@dataclass(frozen=True)
class ControlResponse:
    request: int
    result: ResultCode

    @classmethod
    def parse(cls, data: bytes) -> ControlResponse:
        if len(data) < 3 or data[0] != OpCode.RESPONSE:
            raise ValueError(f"Not a control point response: {data.hex()}")
        return cls(request=data[1], result=ResultCode(data[2]))


def encode(command: Command) -> bytes:
    match command:
        case RequestControl():
            return bytes([OpCode.REQUEST_CONTROL])
        case StartOrResume():
            return bytes([OpCode.START_OR_RESUME])
        case SetTargetPower(watts):
            return struct.pack("<Bh", OpCode.SET_TARGET_POWER, watts)
        case SetTargetResistance(tenths, encoding):
            parameter = "h" if encoding == "sint16" else "B"
            return struct.pack(f"<B{parameter}", OpCode.SET_TARGET_RESISTANCE, tenths)


def opcode(command: Command) -> OpCode:
    return OpCode(encode(command)[0])


@dataclass(frozen=True)
class TargetFeatures:
    resistance: bool
    power: bool

    @classmethod
    def parse(cls, data: bytes) -> TargetFeatures:
        _machine, target = struct.unpack_from("<II", data)
        return cls(resistance=bool(target & 1 << 2), power=bool(target & 1 << 3))


@dataclass(frozen=True)
class ResistanceRange:
    """Resistance levels in tenths, as the trainer reports them."""

    minimum: int
    maximum: int
    step: int

    @classmethod
    def parse(cls, data: bytes) -> ResistanceRange:
        minimum, maximum, step = struct.unpack_from("<hhH", data)
        return cls(minimum, maximum, max(step, 1))

    def tenths_at(self, percent: float) -> int:
        clamped = min(max(percent, 0.0), 100.0)
        raw = self.minimum + clamped / 100 * (self.maximum - self.minimum)
        return self.minimum + round((raw - self.minimum) / self.step) * self.step

    @property
    def step_percent(self) -> float:
        return self.percent_of(self.minimum + self.step)

    def percent_of(self, tenths: float) -> float:
        if self.maximum == self.minimum:
            return 0.0
        return (tenths - self.minimum) / (self.maximum - self.minimum) * 100


@dataclass(frozen=True)
class PowerRange:
    minimum: int
    maximum: int

    @classmethod
    def parse(cls, data: bytes) -> PowerRange:
        minimum, maximum, _step = struct.unpack_from("<hhH", data)
        return cls(minimum, maximum)

    def clamp(self, watts: int) -> int:
        return min(max(watts, self.minimum), self.maximum)


@dataclass(frozen=True)
class _Field:
    flag: int
    size: int
    signed: bool
    name: str | None = None
    scale: float = 1.0


# Indoor Bike Data fields in wire order. Bit 0 is inverted: when clear, instantaneous speed is present.
_INDOOR_BIKE_FIELDS = (
    _Field(0, 2, False, "speed_kmh", 0.01),
    _Field(1, 2, False),  # average speed
    _Field(2, 2, False, "cadence_rpm", 0.5),
    _Field(3, 2, False),  # average cadence
    _Field(4, 3, False),  # total distance
    _Field(5, 2, True),  # resistance level
    _Field(6, 2, True, "power_w"),
    _Field(7, 2, True),  # average power
    _Field(8, 2, False),  # total energy
    _Field(8, 2, False),  # energy per hour
    _Field(8, 1, False),  # energy per minute
    _Field(9, 1, False, "heart_rate_bpm"),
    _Field(10, 1, False),  # metabolic equivalent
    _Field(11, 2, False),  # elapsed time
    _Field(12, 2, False),  # remaining time
)


@dataclass(frozen=True)
class IndoorBikeData:
    speed_kmh: float | None = None
    cadence_rpm: float | None = None
    power_w: float | None = None
    heart_rate_bpm: float | None = None

    @classmethod
    def parse(cls, data: bytes) -> IndoorBikeData:
        (flags,) = struct.unpack_from("<H", data)
        present = flags ^ 1  # flip "more data" so every bit reads as "field present"
        offset = 2
        values: dict[str, float] = {}
        for field in _INDOOR_BIKE_FIELDS:
            if not present & 1 << field.flag:
                continue
            raw = int.from_bytes(data[offset : offset + field.size], "little", signed=field.signed)
            offset += field.size
            if field.name is not None:
                values[field.name] = raw * field.scale
        return cls(**values)
