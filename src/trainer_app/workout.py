"""The app's workout model, independent of any file format (ADR 0003)."""

from dataclasses import dataclass, replace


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


def _target_w(step: Step, into_s: float) -> float | None:
    match step:
        case Steady(target=target):
            return _watts(target)
        case Ramp(duration_s=duration_s, start=start, end=end):
            return _watts(start) + (_watts(end) - _watts(start)) * into_s / duration_s
        case FreeRide():
            return None


@dataclass(frozen=True)
class Moment:
    """Where the rider is in a workout at some time into it."""

    step: Step
    target_w: float | None
    time_left_s: float
    repeat: tuple[int, int] | None
    """Which repetition of how many (`(2, 4)` is 2/4) when the step is in a repeat."""
    next_step: Step | None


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

    def _ridden(self) -> list[tuple[Step, tuple[int, int] | None]]:
        """Every step in the order it is ridden, with its repetition when in a repeat."""
        ridden: list[tuple[Step, tuple[int, int] | None]] = []
        for item in self.items:
            if isinstance(item, Repeat):
                for repetition in range(1, item.count + 1):
                    ridden.extend((step, (repetition, item.count)) for step in item.steps)
            else:
                ridden.append((item, None))
        return ridden

    def timeline(self) -> tuple[tuple[int, Step], ...]:
        """Every step in the order it is ridden, with the second into the workout it starts at."""
        timeline: list[tuple[int, Step]] = []
        start = 0
        for step, _ in self._ridden():
            timeline.append((start, step))
            start += step.duration_s
        return tuple(timeline)

    @property
    def duration_s(self) -> int:
        return sum(step.duration_s for step, _ in self._ridden())

    def at(self, seconds: float) -> Moment | None:
        """Where the rider is `seconds` into the workout; None once it is over."""
        ridden = self._ridden()
        start = 0
        for index, (step, repeat) in enumerate(ridden):
            if seconds < start + step.duration_s:
                following = ridden[index + 1][0] if index + 1 < len(ridden) else None
                into_s = seconds - start
                return Moment(step, _target_w(step, into_s), step.duration_s - into_s, repeat, following)
            start += step.duration_s
        return None
