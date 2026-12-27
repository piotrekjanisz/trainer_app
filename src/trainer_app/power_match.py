"""Power match: ERG corrected so the power meter, not the trainer, reads the wanted watts (ADR 0002).

Samples and time in, trainer target out; no Bluetooth or screen here.
"""

from collections import deque
from dataclasses import dataclass
from enum import Enum, auto

from trainer_app.modes import Erg, Mode
from trainer_app.readings import Sample

FIRST_ESTIMATE_AFTER_S = 60.0
WINDOW_S = 180.0
SETTLE_S = 10.0  # the trainer is still settling on a new target until then
UPDATE_EVERY_S = 30.0
MIN_CHANGE_W = 2
MAX_STEP = 0.01  # of the current target, per update
MIN_CADENCE_RPM = 40
WARNING_DRIFT = 0.10
MAX_DRIFT = 0.15  # beyond this the power meter is not trusted


class Level(Enum):
    OK = auto()
    WARNING = auto()
    ERROR = auto()


@dataclass(frozen=True)
class Learning:
    """Not enough usable riding yet for a first ratio."""


@dataclass(frozen=True)
class Correction:
    percent: float  # how far the power meter reads above the trainer
    level: Level


@dataclass(frozen=True)
class _Moment:
    """One usable moment of riding, as both sources saw it."""

    at: float
    power_meter_w: float
    trainer_w: float


class PowerMatch:
    def __init__(self, on: bool = True) -> None:
        """A new one for each trainer and power meter pair: the correction ratio belongs to the pair."""
        self.on = on
        self._window: deque[_Moment] = deque()
        self._window_ratio: float | None = None  # power meter W / trainer W over the window, once there is enough
        self._learned_ratio: float | None = None  # the last window ratio inside the limit
        self._applied_ratio = 1.0  # the correction ratio the trainer's target is divided by
        self._updated_at: float | None = None
        self._usable_s = 0.0
        self._last_usable_at: float | None = None
        self._meter_sending = False
        self._target: int | None = None
        self._settling_since = 0.0

    def record(self, at: float, mode: Mode, trainer: Sample, power_meter: Sample) -> None:
        """`trainer` and `power_meter` are each source's latest reading, empty once stale."""
        self._meter_sending = power_meter.power_w is not None
        if not isinstance(mode, Erg) or trainer.power_w is None:
            self._settling_since = at  # back in ERG, or back at all, the trainer settles on its target again
        moment = self._usable(at, mode, trainer, power_meter)
        if moment is None:
            self._last_usable_at = None
            return
        if self._last_usable_at is not None:
            self._usable_s += at - self._last_usable_at
        self._last_usable_at = at
        self._window.append(moment)
        while self._window[0].at <= at - WINDOW_S:
            self._window.popleft()
        trainer_sum = sum(moment.trainer_w for moment in self._window)
        if self._usable_s >= FIRST_ESTIMATE_AFTER_S and trainer_sum > 0:
            self._window_ratio = sum(moment.power_meter_w for moment in self._window) / trainer_sum
            if not self._beyond_limit():
                self._learned_ratio = self._window_ratio

    def target(self, wanted: Erg, at: float) -> int:
        """The watts to send the trainer."""
        if self.on:
            self._update(wanted, at)
            target = _trainer_w(wanted, self._applied_ratio)
        else:
            target = wanted.watts
        if target != self._target:
            self._target = target
            self._settling_since = at
        return target

    def wanted_for(self, trainer_w: int) -> int:
        """The wanted watts a trainer target stands for: the other way round from `target`."""
        return round(trainer_w * self._applied_ratio) if self.on else trainer_w

    @property
    def matched(self) -> bool:
        """Whether the trainer is following the power meter right now."""
        return self.on and self._meter_sending and self._learned_ratio is not None and not self._beyond_limit()

    def reading(self) -> Learning | Correction | None:
        """What the MATCH metric shows; None while switched off or while the power meter is away."""
        if not self.on or not self._meter_sending:
            return None
        if self._window_ratio is None:
            return Learning()
        drift = _drift(self._window_ratio)
        level = Level.ERROR if self._beyond_limit() else Level.WARNING if abs(drift) >= WARNING_DRIFT else Level.OK
        return Correction(round(drift * 100, 2), level)

    def toggle(self) -> None:
        """Switched back on, it applies the ratio learned in the meantime straight away."""
        self.on = not self.on
        self._updated_at = None

    def _update(self, wanted: Erg, at: float) -> None:
        """Moves the applied ratio toward the learned one: all at once at first, then in small, rare steps."""
        if self._learned_ratio is None or self._beyond_limit() or not self._meter_sending:
            return
        if self._updated_at is None:
            self._applied_ratio, self._updated_at = self._learned_ratio, at
            return
        current = _trainer_w(wanted, self._applied_ratio)
        ideal = _trainer_w(wanted, self._learned_ratio)
        if at - self._updated_at < UPDATE_EVERY_S or abs(ideal - current) < MIN_CHANGE_W:
            return
        step = max(1, int(current * MAX_STEP))
        self._applied_ratio = wanted.watts / (current + max(-step, min(step, ideal - current)))
        self._updated_at = at

    def _beyond_limit(self) -> bool:
        return self._window_ratio is not None and abs(_drift(self._window_ratio)) > MAX_DRIFT

    def _usable(self, at: float, mode: Mode, trainer: Sample, power_meter: Sample) -> _Moment | None:
        """This moment of riding, if it can teach the ratio anything."""
        cadence_rpm = power_meter.cadence_rpm if power_meter.cadence_rpm is not None else trainer.cadence_rpm
        if (
            not isinstance(mode, Erg)
            or trainer.power_w is None
            or power_meter.power_w is None
            or cadence_rpm is None
            or cadence_rpm < MIN_CADENCE_RPM
            or self._target is None
            or at - self._settling_since < SETTLE_S
        ):
            return None
        return _Moment(at, power_meter.power_w, trainer.power_w)


def _trainer_w(wanted: Erg, ratio: float) -> int:
    """The trainer target that makes the power meter read the wanted watts, at this ratio."""
    return round(wanted.watts / ratio)


def _drift(ratio: float) -> float:
    """To 0.01%, so that 180 W against 200 W counts as exactly 10% off."""
    return round(ratio - 1, 4)
