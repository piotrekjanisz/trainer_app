"""Riding a workout: the workout clock, intensity, and what the trainer should be doing (ADR 0003).

Samples and time in, the wanted mode and what to show out; no Bluetooth or screen here.
"""

import math
from collections import deque
from dataclasses import dataclass

from trainer_app.modes import Erg, Mode, Resistance, nudged_resistance
from trainer_app.power_zone import Zone, percent_of_ftp
from trainer_app.readings import Sample
from trainer_app.workout import FreeRide, Ramp, RiddenStep, Target, Watts, Workout

PEDALLING_RPM = 20
MIN_INTENSITY_PERCENT = 50
MAX_INTENSITY_PERCENT = 150
IN_TARGET_WINDOW_S = 3.0
IN_TARGET_MARGIN = 0.05
PAUSE_AFTER_S = 3.0  # without pedalling, the clock stops this long after the last pedal stroke
ENDING_SOON_S = 10  # the interval clock warns of the next step this long before it


@dataclass(frozen=True)
class StepView:
    """A step at its place in the workout. Its watts are at the current intensity, and None in a free-ride step."""

    start_s: int
    end_s: int
    label: str | None
    repeat: tuple[int, int] | None  # which repetition of how many: (2, 4) is 2/4
    ramp: bool  # its two ends can round to the same watts
    from_w: int | None
    to_w: int | None
    zone: Zone | None  # a ramp's is that of its middle; None in a free-ride step or without an FTP


@dataclass(frozen=True)
class WorkoutView:
    name: str
    duration_s: int
    steps: tuple[StepView, ...]  # as ridden, repeats unrolled; the same object until the intensity changes
    step_index: int  # of the current step
    elapsed_s: float  # the workout clock
    interval_left_s: int  # whole seconds left in the current step, rounded up
    ending_soon: bool  # the current step, which may be the last, ends within ENDING_SOON_S; paused or not
    paused: bool  # which it also is before the first pedal stroke
    intensity_percent: int
    target_w: int | None  # the current target, at the intensity; None in a free-ride step
    target_percent_ftp: int | None  # None without a target or an FTP
    in_target: bool  # the 3 s average of the power shown is within 5% of the target


class WorkoutRide:
    def __init__(self, workout: Workout, ftp: int | None = None) -> None:
        """`workout` has its targets in watts; with the rider's FTP, the view also has them as % FTP, and power zones."""
        self._workout = workout
        self._ftp = ftp
        self._elapsed_s = 0.0
        self._since: float | None = None  # when the clock last started running; None while it is stopped
        self._pedalled_at = 0.0  # the clock runs until PAUSE_AFTER_S after this
        self._held = False  # paused with space: only space resumes it
        self.intensity_percent = 100
        self._resistance_percent = 0.0  # the rider's last resistance
        self._power: deque[tuple[float, float]] = deque()  # (at, watts) of the power shown, over the last 3 s
        self._in_erg = True  # following the workout's targets, rather than riding at the rider's resistance
        self._steps = self._steps_at_intensity()  # kept, as the view is asked for many times a second

    def record(self, at: float, shown: Sample) -> None:
        """`shown` is the power and cadence on screen."""
        if shown.power_w is not None:
            self._power.append((at, shown.power_w))
        while self._power and self._power[0][0] <= at - IN_TARGET_WINDOW_S:
            self._power.popleft()
        pedalling = shown.cadence_rpm is not None and shown.cadence_rpm >= PEDALLING_RPM
        if self._since is not None and self.paused(at):
            self._stop(at)
        if pedalling:
            self._pedalled_at = at
            if self._since is None and not self._held:
                self._since = at

    def nudge_intensity(self, up: bool) -> None:
        """Left and right: applies to the whole workout, whatever the trainer is doing now."""
        changed = self.intensity_percent + (1 if up else -1)
        if MIN_INTENSITY_PERCENT <= changed <= MAX_INTENSITY_PERCENT:
            self.intensity_percent = changed
            self._steps = self._steps_at_intensity()

    def nudge_resistance(self, up: bool, trainer_step_percent: float = 0.0) -> None:
        """Up and down, in resistance mode and in a free-ride step."""
        resistance = nudged_resistance(Resistance(self._resistance_percent), up, trainer_step_percent)
        self._resistance_percent = resistance.percent

    def ride_resistance(self, percent: float) -> None:
        """`r`: the rider sets the resistance; the workout keeps running as guidance."""
        self._in_erg = False
        self._resistance_percent = percent

    @property
    def follows_erg(self) -> bool:
        """In ERG at the workout's targets (a free-ride step aside), rather than in resistance mode."""
        return self._in_erg

    def follow_in_erg(self) -> None:
        """`e`: back to ERG at the workout's targets."""
        self._in_erg = True

    def toggle_pause(self, at: float) -> None:
        """Space: pauses the clock, or resumes it, even without pedalling (until it pauses by itself again)."""
        resume = self.paused(at)
        self._stop(at)
        self._held = not resume
        if resume:
            self._since = self._pedalled_at = at

    def elapsed_s(self, at: float) -> float:
        """The workout clock: the time ridden into the workout."""
        if self._since is None:
            return self._elapsed_s
        return self._elapsed_s + max(0.0, self._stops_at(at) - self._since)

    def paused(self, at: float) -> bool:
        """Whether the clock is stopped, which it also is before the first pedal stroke."""
        return self._since is None or at >= self._pedalled_at + PAUSE_AFTER_S

    def _stops_at(self, at: float) -> float:
        return min(at, self._pedalled_at + PAUSE_AFTER_S)

    def _stop(self, at: float) -> None:
        self._elapsed_s = self.elapsed_s(at)
        self._since = None

    def _target_w(self, at: float) -> int | None:
        """The current step's target, at the intensity; None in a free-ride step and once the workout is over."""
        moment = self._workout.at(self.elapsed_s(at))
        return None if moment is None or moment.target_w is None else self._scaled(moment.target_w)

    def _in_target(self, at: float, target_w: int | None) -> bool:
        if target_w is None:
            return False
        recent = [watts for recorded_at, watts in self._power if recorded_at > at - IN_TARGET_WINDOW_S]
        return bool(recent) and abs(sum(recent) / len(recent) - target_w) <= target_w * IN_TARGET_MARGIN

    def done(self, at: float) -> bool:
        return self._workout.at(self.elapsed_s(at)) is None

    def wanted(self, at: float) -> Mode | None:
        """What the trainer should be doing; None once the workout is over."""
        if self.done(at):
            return None
        target_w = self._target_w(at)
        if not self._in_erg or target_w is None:
            return Resistance(self._resistance_percent)
        return Erg(target_w)

    def view(self, at: float) -> WorkoutView | None:
        """What there is to show; None once the workout is over."""
        elapsed_s = self.elapsed_s(at)
        moment = self._workout.at(elapsed_s)
        if moment is None:
            return None
        target_w = self._target_w(at)
        interval_left_s = math.ceil(moment.time_left_s)
        return WorkoutView(
            name=self._workout.name,
            duration_s=self._workout.duration_s,
            steps=self._steps,
            step_index=moment.index,
            elapsed_s=elapsed_s,
            interval_left_s=interval_left_s,
            ending_soon=interval_left_s <= ENDING_SOON_S,
            paused=self.paused(at),
            intensity_percent=self.intensity_percent,
            target_w=target_w,
            target_percent_ftp=None if target_w is None or self._ftp is None else percent_of_ftp(target_w, self._ftp),
            in_target=self._in_target(at, target_w),
        )

    def _steps_at_intensity(self) -> tuple[StepView, ...]:
        return tuple(self._step_view(ridden) for ridden in self._workout.ridden)

    def _step_view(self, ridden: RiddenStep) -> StepView:
        step = ridden.step
        from_w = to_w = zone = None
        if not isinstance(step, FreeRide):
            start, end = (step.start, step.end) if isinstance(step, Ramp) else (step.target, step.target)
            from_w, to_w = self._scaled(_w(start)), self._scaled(_w(end))
            if self._ftp is not None:
                zone = Zone.of(self._scaled((_w(start) + _w(end)) / 2), self._ftp)
        return StepView(
            start_s=ridden.start_s,
            end_s=ridden.end_s,
            label=step.label,
            repeat=ridden.repeat,
            ramp=isinstance(step, Ramp),
            from_w=from_w,
            to_w=to_w,
            zone=zone,
        )

    def _scaled(self, target_w: float) -> int:
        return round(target_w * self.intensity_percent / 100)


def _w(target: Target) -> int:
    assert isinstance(target, Watts), "the workout is in watts"
    return target.watts
