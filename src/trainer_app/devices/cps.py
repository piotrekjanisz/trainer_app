"""The Bluetooth Cycling Power Service: what a power meter sends."""

import struct
from dataclasses import dataclass

CYCLING_POWER_SERVICE = "00001818-0000-1000-8000-00805f9b34fb"
CYCLING_POWER_MEASUREMENT = "00002a63-0000-1000-8000-00805f9b34fb"

# Flags of the optional fields before the crank revolution data, with their sizes in bytes:
# pedal power balance, accumulated torque, wheel revolution data.
_FIELDS_BEFORE_CRANK = [(1 << 0, 1), (1 << 2, 2), (1 << 4, 6)]
CRANK_REVOLUTION_DATA_PRESENT = 1 << 5
STOPPED_AFTER_S = 3.0  # without a new crank revolution, the rider has stopped pedalling


@dataclass(frozen=True)
class Crank:
    """Cumulative crank revolutions and the time of the last one, in 1/1024 s; both wrap at 65536."""

    revolutions: int
    time_1024: int


@dataclass(frozen=True)
class Measurement:
    power_w: int
    crank: Crank | None = None


def parse_measurement(data: bytes) -> Measurement:
    """Instantaneous power, and crank revolution data if present. Balance, torque and the rest are ignored."""
    flags, power = struct.unpack_from("<Hh", data)
    if not flags & CRANK_REVOLUTION_DATA_PRESENT:
        return Measurement(power)
    offset = 4 + sum(size for flag, size in _FIELDS_BEFORE_CRANK if flags & flag)
    revolutions, time_1024 = struct.unpack_from("<HH", data, offset)
    return Measurement(power, Crank(revolutions, time_1024))


class Cadence:
    """Crank cadence from successive crank revolution data."""

    def __init__(self) -> None:
        self._last: Crank | None = None
        self._last_at = 0.0
        self._rpm: float | None = None

    def age_s(self, at: float) -> float:
        """How long before `at` the crank last turned, as far as the data has told."""
        return at - self._last_at

    def update(self, crank: Crank, at: float) -> float | None:
        """`at` is when the data arrived, in seconds. None until there are two events to compare."""
        last = self._last
        if last is not None and crank.time_1024 == last.time_1024:  # no revolution since the last event
            if at - self._last_at > STOPPED_AFTER_S:
                self._rpm = 0
            return self._rpm
        self._last, self._last_at = crank, at
        if last is not None:
            revolutions = (crank.revolutions - last.revolutions) % 65536
            elapsed_1024 = (crank.time_1024 - last.time_1024) % 65536
            self._rpm = revolutions * 60 * 1024 / elapsed_1024
        return self._rpm
