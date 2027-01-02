"""The app's workout model, independent of any file format (ADR 0003)."""

from dataclasses import dataclass, replace
from functools import cached_property
from itertools import accumulate


@dataclass(frozen=True)
class Watts:
    watts: int


@dataclass(frozen=True)
class PercentFtp:
    percent: float


type Target = Watts | PercentFtp


@dataclass(frozen=True)
class Steady:
    duration_s: int
    target: Target
    label: str | None = None


@dataclass(frozen=True)
class Ramp:
    duration_s: int
    start: Target
    end: Target
    label: str | None = None


@dataclass(frozen=True)
class FreeRide:
    duration_s: int
    label: str | None = None


type Step = Steady | Ramp | FreeRide


@dataclass(frozen=True)
class Repeat:
    """A block of steps ridden `count` times in a row. One level only: it holds no repeat."""

    count: int
    steps: tuple[Step, ...]


class MissingFtp(ValueError):
    """The workout has % FTP targets but the rider's FTP is not known."""


def _step_in_watts(step: Step, ftp: int | None) -> Step:
    def watts(target: Target) -> Watts:
        if isinstance(target, Watts):
            return target
        if ftp is None:
            raise MissingFtp("the workout's targets are in % FTP, but the FTP is missing")
        return Watts(round(ftp * target.percent / 100))

    match step:
        case Steady(target=target):
            return replace(step, target=watts(target))
        case Ramp(start=start, end=end):
            return replace(step, start=watts(start), end=watts(end))
        case FreeRide():
            return step


def _watts(target: Target) -> int:
    if isinstance(target, PercentFtp):
        raise TypeError("a % FTP target has no watts until the workout is put in watts with the rider's FTP")
    return target.watts


@dataclass(frozen=True)
class RiddenStep:
    """A step at its place in the workout, with the repeats unrolled."""

    step: Step
    start_s: int
    repeat: tuple[int, int] | None
    """Which repetition of how many (`(2, 4)` is 2/4) when the step is in a repeat."""

    @property
    def end_s(self) -> int:
        return self.start_s + self.step.duration_s

    @property
    def ends_w(self) -> tuple[int, int] | None:
        """The targets it starts and ends at, the same for a steady step; None in a free-ride step."""
        match self.step:
            case Steady(target=target):
                return _watts(target), _watts(target)
            case Ramp(start=start, end=end):
                return _watts(start), _watts(end)
            case FreeRide():
                return None

    def target_w(self, into_s: float) -> float | None:
        """The target `into_s` seconds into the step, which a ramp moves evenly; None in a free-ride step."""
        if self.ends_w is None:
            return None
        start_w, end_w = self.ends_w
        return start_w + (end_w - start_w) * into_s / self.step.duration_s


@dataclass(frozen=True)
class Moment:
    """Where the rider is in a workout at some time into it."""

    index: int  # of the current step, in `Workout.ridden`
    target_w: float | None
    time_left_s: float


@dataclass(frozen=True)
class Workout:
    name: str
    items: tuple[Step | Repeat, ...]

    def in_watts(self, ftp: int | None) -> Workout:
        """The same workout with every % FTP target turned into watts with the rider's FTP.

        Raises MissingFtp when there is a % FTP target and no FTP."""
        items = tuple(
            Repeat(item.count, tuple(_step_in_watts(step, ftp) for step in item.steps))
            if isinstance(item, Repeat)
            else _step_in_watts(item, ftp)
            for item in self.items
        )
        return Workout(self.name, items)

    @cached_property
    def ridden(self) -> tuple[RiddenStep, ...]:
        """Every step in the order it is ridden."""
        unrolled: list[tuple[Step, tuple[int, int] | None]] = []
        for item in self.items:
            if isinstance(item, Repeat):
                for repetition in range(1, item.count + 1):
                    unrolled.extend((step, (repetition, item.count)) for step in item.steps)
            else:
                unrolled.append((item, None))
        starts = accumulate((step.duration_s for step, _ in unrolled), initial=0)
        return tuple(RiddenStep(step, start_s, repeat) for (step, repeat), start_s in zip(unrolled, starts))

    @property
    def duration_s(self) -> int:
        return sum(ridden.step.duration_s for ridden in self.ridden)

    def at(self, seconds: float) -> Moment | None:
        """Where the rider is `seconds` into the workout; None once it is over."""
        for index, ridden in enumerate(self.ridden):
            if seconds < ridden.end_s:
                return Moment(index, ridden.target_w(seconds - ridden.start_s), ridden.end_s - seconds)
        return None


DEFAULT_RIDE = Workout("Free ride", (FreeRide(1800, label="Free ride"),))  # what is ridden when no workout is given
