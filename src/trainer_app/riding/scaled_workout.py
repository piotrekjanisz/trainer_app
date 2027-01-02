"""The workout at the rider's intensity: its target at each moment, and what to show of it (ADR 0003).

An immutable value: the time ridden in, watts and a view out. It knows nothing of modes, resistance or the trainer.
"""

import math
from dataclasses import dataclass, replace
from functools import cached_property

from trainer_app.workouts.power_zone import Zone
from trainer_app.workouts.workout import Moment, Ramp, RiddenStep, Workout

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
    ending_soon: bool  # the current step ends within ENDING_SOON_S, and it or the next one has a target
    intensity_percent: int

    @property
    def over(self) -> bool:
        return self.step_index is None

    @property
    def has_target(self) -> bool:
        """Whether the current step has one, rather than being ridden in manual control."""
        return self.step_index is not None and self.steps[self.step_index].from_w is not None


@dataclass(frozen=True)
class ScaledWorkout:
    """A workout in watts, at the rider's intensity; with the rider's FTP, its view also has power zones.

    Every `elapsed_s` is the time ridden, as the ride's clock has it.
    """

    workout: Workout
    ftp: int | None = None
    intensity_percent: int = 100

    def nudged(self, up: bool) -> ScaledWorkout:
        """At 1% more or less intensity, within 50-150%."""
        changed = self.intensity_percent + (1 if up else -1)
        if not MIN_INTENSITY_PERCENT <= changed <= MAX_INTENSITY_PERCENT:
            return self
        return replace(self, intensity_percent=changed)

    def over(self, elapsed_s: float) -> bool:
        """Whether the last step has ended, and Extensions are ridden."""
        return self.workout.at(elapsed_s) is None

    @property
    def has_targets(self) -> bool:
        """Whether any step has one."""
        return any(ridden.ends_w is not None for ridden in self.workout.ridden)

    def target_w(self, elapsed_s: float) -> int | None:
        """The current step's target, at the intensity; None in a free-ride step and once the workout is over."""
        moment = self.workout.at(elapsed_s)
        return None if moment is None or moment.target_w is None else self._scaled(moment.target_w)

    def view(self, elapsed_s: float) -> WorkoutView:
        moment = self.workout.at(elapsed_s)
        if moment is None:
            left_s = EXTENSION_S - (elapsed_s - self.workout.duration_s) % EXTENSION_S
        else:
            left_s = moment.time_left_s
        interval_left_s = math.ceil(left_s)
        return WorkoutView(
            name=self.workout.name,
            duration_s=self.workout.duration_s,
            steps=self._steps,
            step_index=None if moment is None else moment.index,
            interval_left_s=interval_left_s,
            ending_soon=moment is not None
            and interval_left_s <= ENDING_SOON_S
            and (moment.target_w is not None or self._target_after(moment)),
            intensity_percent=self.intensity_percent,
        )

    def _target_after(self, moment: Moment) -> bool:
        """Whether the step after the current one has a target; an Extension has none."""
        return self.target_w(self.workout.ridden[moment.index].end_s) is not None

    @cached_property  # as the view is asked for many times a second
    def _steps(self) -> tuple[StepView, ...]:
        return tuple(self._step_view(ridden) for ridden in self.workout.ridden)

    def _step_view(self, ridden: RiddenStep) -> StepView:
        step = ridden.step
        from_w = to_w = zone = None
        if ridden.ends_w is not None:
            start_w, end_w = ridden.ends_w
            from_w, to_w = self._scaled(start_w), self._scaled(end_w)
            if self.ftp is not None:
                zone = Zone.of(self._scaled((start_w + end_w) / 2), self.ftp)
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
