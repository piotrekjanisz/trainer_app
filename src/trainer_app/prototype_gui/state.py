"""PROTOTYPE: the real Ride on the demo devices, fast-forwarded into the workout, as one snapshot per frame."""

import random
import time
from collections import deque
from dataclasses import dataclass, field, replace

from trainer_app.link import Retrying, Status
from trainer_app.modes import Erg, Mode
from trainer_app.power_match import Correction, Level
from trainer_app.readings import Sample, Source
from trainer_app.ride import Ride
from trainer_app.ride_control import View
from trainer_app.rig import Rig
from trainer_app.simulator import Demo
from trainer_app.trainer import Capabilities
from trainer_app.workout import FreeRide, Ramp, Step, Workout


class Clock:
    """Time that can be wound forward before the ride starts, and then runs on by itself."""

    def __init__(self) -> None:
        self.wound = 0.0
        self.started: float | None = None

    def __call__(self) -> float:
        return self.wound + (0.0 if self.started is None else time.monotonic() - self.started)


@dataclass(frozen=True)
class Block:
    """A step at the current intensity, with its place in the workout."""

    start: float
    end: float
    from_w: float | None
    to_w: float | None
    label: str
    repeat: tuple[int, int] | None
    ramp: bool
    planned_w: float | None  # halfway through it, at 100% intensity: what its zone colour comes from

    @property
    def seconds(self) -> int:
        return round(self.end - self.start)

    @property
    def target(self) -> str:
        if self.from_w is None or self.to_w is None:
            return "Free ride"
        return f"{self.from_w:.0f}–{self.to_w:.0f} W" if self.ramp else f"{self.from_w:.0f} W"

    @property
    def title(self) -> str:
        return " ".join(p for p in (self.label, f"{self.repeat[0]}/{self.repeat[1]}" if self.repeat else "") if p)


@dataclass
class State:
    view: View
    ride: Ride
    ftp: int
    mode: Mode
    name: str
    running: bool  # a workout is
    paused: bool
    done: bool
    intensity: int
    at: float  # into the workout, or since the start without one
    total: float
    blocks: list[Block]
    index: int
    history: dict[int, float]  # smoothed power by second of `at`
    power: float = 0.0  # eased, for things that move
    statuses: dict[Source, Status] = field(default_factory=dict)

    @property
    def block(self) -> Block | None:
        return self.blocks[self.index] if self.running else None

    @property
    def next(self) -> Block | None:
        return self.blocks[self.index + 1] if self.running and self.index + 1 < len(self.blocks) else None

    @property
    def target_w(self) -> float | None:
        if self.view.workout is not None:
            return self.view.workout.target_w
        return self.mode.watts if isinstance(self.mode, Erg) else None

    @property
    def smooth_w(self) -> float | None:
        """The 3 s average, which in-target is judged on."""
        return self.history.get(int(self.at), self.history.get(int(self.at) - 1))

    @property
    def off_target(self) -> float | None:
        """Watts above (+) or below (-) the target; None without one."""
        return None if self.target_w is None or self.smooth_w is None else self.smooth_w - self.target_w

    @property
    def in_target(self) -> bool:
        off = self.off_target
        return off is not None and self.target_w is not None and abs(off) <= self.target_w * 0.05


@dataclass
class Session:
    """The ride and what the prototype keeps beside it."""

    workout: Workout | None
    ftp: int
    clock: Clock = field(default_factory=Clock)
    history: dict[int, float] = field(default_factory=dict)
    recent: deque[tuple[float, float]] = field(default_factory=deque)
    eased: float = 0.0
    trouble: bool = False  # pretend a sensor dropped and power match is far off, to see how that looks

    def __post_init__(self) -> None:
        self.demo = Demo()
        connectors = {Source.TRAINER: self.demo.trainer, Source.HEART_RATE_STRAP: self.demo.strap,
                      Source.POWER_METER: self.demo.power_meter}
        self.ride = Ride(Rig.fixed(connectors), self.workout, self.ftp, now=self.clock)

    def wind(self, seconds: float) -> None:
        """Rides `seconds` of the workout in an instant, with a pretend rider."""
        control, power, heart = self.ride._control, 0.0, 95.0
        control.trainer_connected(Capabilities(power=range(900), resistance=None), 0.0)  # type: ignore[arg-type]
        if self.workout is None:
            control.target(Erg(200), 0.0)
        for half in range(int(seconds * 2)):
            at = self.clock.wound = half / 2
            wanted = control._wanted
            target = wanted.watts if isinstance(wanted, Erg) else 130
            power += (target - power) * 0.3
            heart += (95 + power / 3.6 - heart) * 0.012
            shown = max(0.0, power + random.gauss(0, 5))
            control.record(Source.TRAINER, Sample(shown * 1.03, 88, 34.0, heart), at)
            control.record(Source.POWER_METER, Sample(shown, random.gauss(89, 1.2), None, None), at)
            if half % 2:
                control.tick(at)
                write = control.next_write(at)
                if write is not None:
                    control.write_finished(write, write.target)
            self.sample()
        self._rider = power
        control.trainer_lost()

    def go(self) -> None:
        self.clock.started = time.monotonic()

    def settle(self) -> None:
        """Starts the demo trainer at the power the wound-forward ride ended on."""
        trainer = self.demo._trainer
        if trainer is not None and self._rider:
            trainer._power_w, self._rider = self._rider * 1.03, 0.0

    def sample(self) -> None:
        """Keeps the 3 s mean of the power shown for each second ridden."""
        at = self.clock()
        view = self.ride.view()
        ride = self.ride._control._ride
        if view.shown.power_w is not None:
            self.recent.append((at, view.shown.power_w))
        while self.recent and self.recent[0][0] < at - 3:
            self.recent.popleft()
        if self.recent and not (ride is not None and ride.paused(at)):
            second = int(at if ride is None else ride.elapsed_s(at))
            self.history[second] = sum(w for _, w in self.recent) / len(self.recent)

    def state(self) -> State:
        at, view, control = self.clock(), self.ride.view(), self.ride._control
        ride = control._ride
        intensity = 100 if ride is None else ride.intensity_percent
        blocks = [] if self.workout is None else _blocks(self.workout, intensity / 100)
        into = at if ride is None else ride.elapsed_s(at)
        self.eased += ((view.shown.power_w or 0) - self.eased) * 0.12
        statuses = dict(self.ride.statuses)
        if self.trouble:
            statuses[Source.HEART_RATE_STRAP] = Retrying("Connection lost")
            view = replace(view, match=Correction(-16.2, Level.ERROR))
        return State(
            statuses=statuses, view=view, ride=self.ride, ftp=self.ftp, mode=control._wanted,
            name="Free ride" if self.workout is None else self.workout.name,
            running=ride is not None, paused=ride is not None and ride.paused(at), done=control._workout_done,
            intensity=intensity, at=into, total=0 if self.workout is None else self.workout.duration_s, blocks=blocks,
            index=next((i for i, b in enumerate(blocks) if into < b.end), len(blocks) - 1),
            history=self.history, power=self.eased,
        )


def _blocks(workout: Workout, scale: float) -> list[Block]:
    start, blocks = 0.0, []
    for step, repeat in workout._ridden():
        low, high = _watts(step)
        blocks.append(Block(start, start + step.duration_s, None if low is None else low * scale,
                            None if high is None else high * scale, step.label or "", repeat, isinstance(step, Ramp),
                            None if low is None or high is None else (low + high) / 2))
        start += step.duration_s
    return blocks


def _watts(step: Step) -> tuple[float | None, float | None]:
    if isinstance(step, FreeRide):
        return None, None
    if isinstance(step, Ramp):
        return step.start.watts, step.end.watts  # type: ignore[union-attr]
    return step.target.watts, step.target.watts  # type: ignore[union-attr]


def zone(watts: float, ftp: int) -> int:
    """0-6 for Z1-Z7 (Coggan), from the whole % FTP: the watts are rounded, and 138 W is still 55% of 250."""
    return sum(round(watts / ftp * 100) > limit for limit in (55, 75, 90, 105, 120, 150))
