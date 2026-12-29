"""Riding a workout: the intensity, and what the trainer should be doing at each moment of it (ADR 0003).

The time ridden in, the wanted mode and what to show out; no Bluetooth or screen here.
"""

import math
from dataclasses import dataclass

from trainer_app.modes import Erg, Mode, Resistance, nudged_resistance
from trainer_app.power_zone import Zone, percent_of_ftp
from trainer_app.workout import Ramp, RiddenStep, Workout

MIN_INTENSITY_PERCENT = 50
MAX_INTENSITY_PERCENT = 150
EXTENSION_S = 300  # after the workout: one after another, without a target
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

    @property
    def duration_s(self) -> int:
        return self.end_s - self.start_s


@dataclass(frozen=True)
class WorkoutView:
    """Also after the workout's end, when Extensions are ridden."""

    name: str
    duration_s: int  # without Extensions
    steps: tuple[StepView, ...]  # as ridden, repeats unrolled; the same object until the intensity changes
    step_index: int | None  # of the current step; None in an Extension
    interval_left_s: int  # whole seconds left in the current step or Extension, rounded up
    ending_soon: bool  # the current step, which may be the last, ends within ENDING_SOON_S; never an Extension
    intensity_percent: int
    target_percent_ftp: int | None  # the current target's; None without a target or an FTP

    @property
    def over(self) -> bool:
        return self.step_index is None


class WorkoutRide:
    """Every `elapsed_s` is the time ridden, as the ride's clock has it."""

    def __init__(self, workout: Workout, ftp: int | None = None) -> None:
        """`workout` has its targets in watts; with the rider's FTP, the view also has them as % FTP, and power zones."""
        self._workout = workout
        self._ftp = ftp
        self.intensity_percent = 100
        self.resistance_percent = 0.0  # the rider's last resistance
        self._in_erg = True  # following the workout's targets, rather than riding at the rider's resistance
        self._steps = self._steps_at_intensity()  # kept, as the view is asked for many times a second

    def nudge_intensity(self, up: bool) -> None:
        """Left and right: applies to the whole workout, whatever the trainer is doing now."""
        changed = self.intensity_percent + (1 if up else -1)
        if MIN_INTENSITY_PERCENT <= changed <= MAX_INTENSITY_PERCENT:
            self.intensity_percent = changed
            self._steps = self._steps_at_intensity()

    def nudge_resistance(self, up: bool, trainer_step_percent: float = 0.0) -> None:
        """Up and down, in resistance mode and in a free-ride step."""
        self.resistance_percent = nudged_resistance(
            Resistance(self.resistance_percent), up, trainer_step_percent
        ).percent

    def ride_resistance(self, percent: float) -> None:
        """`r`: the rider sets the resistance; the workout keeps running as guidance."""
        self._in_erg = False
        self.resistance_percent = percent

    @property
    def follows_erg(self) -> bool:
        """In ERG at the workout's targets (a free-ride step aside), rather than in resistance mode."""
        return self._in_erg

    def follow_in_erg(self) -> None:
        """`e`: back to ERG at the workout's targets."""
        self._in_erg = True

    def target_w(self, elapsed_s: float) -> int | None:
        """The current step's target, at the intensity; None in a free-ride step and once the workout is over."""
        moment = self._workout.at(elapsed_s)
        return None if moment is None or moment.target_w is None else self._scaled(moment.target_w)

    def wanted(self, elapsed_s: float) -> Mode | None:
        """What the trainer should be doing; None once the workout is over."""
        if self._workout.at(elapsed_s) is None:
            return None
        target_w = self.target_w(elapsed_s)
        if not self._in_erg or target_w is None:
            return Resistance(self.resistance_percent)
        return Erg(target_w)

    def view(self, elapsed_s: float) -> WorkoutView:
        moment = self._workout.at(elapsed_s)
        if moment is None:
            left_s = EXTENSION_S - (elapsed_s - self._workout.duration_s) % EXTENSION_S
        else:
            left_s = moment.time_left_s
        interval_left_s = math.ceil(left_s)
        target_w = self.target_w(elapsed_s)
        return WorkoutView(
            name=self._workout.name,
            duration_s=self._workout.duration_s,
            steps=self._steps,
            step_index=None if moment is None else moment.index,
            interval_left_s=interval_left_s,
            ending_soon=moment is not None and interval_left_s <= ENDING_SOON_S,
            intensity_percent=self.intensity_percent,
            target_percent_ftp=None if target_w is None or self._ftp is None else percent_of_ftp(target_w, self._ftp),
        )

    def _steps_at_intensity(self) -> tuple[StepView, ...]:
        return tuple(self._step_view(ridden) for ridden in self._workout.ridden)

    def _step_view(self, ridden: RiddenStep) -> StepView:
        step = ridden.step
        from_w = to_w = zone = None
        if ridden.ends_w is not None:
            start_w, end_w = ridden.ends_w
            from_w, to_w = self._scaled(start_w), self._scaled(end_w)
            if self._ftp is not None:
                zone = Zone.of(self._scaled((start_w + end_w) / 2), self._ftp)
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
