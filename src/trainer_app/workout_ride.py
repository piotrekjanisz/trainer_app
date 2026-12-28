"""Riding a workout: the workout clock, intensity, and what the trainer should be doing (ADR 0003).

Samples and time in, the wanted mode and what to show out; no Bluetooth or screen here.
"""

import math
from collections import deque

from trainer_app.modes import Erg, Mode, Resistance, nudged
from trainer_app.power_chart import Block
from trainer_app.readings import Sample
from trainer_app.workout import FreeRide, Ramp, Steady, Step, Target, Watts, Workout

PEDALLING_RPM = 20
MIN_INTENSITY_PERCENT = 50
MAX_INTENSITY_PERCENT = 150
IN_TARGET_WINDOW_S = 3.0
IN_TARGET_MARGIN = 0.05
PAUSE_AFTER_S = 3.0  # without pedalling, the clock stops this long after the last pedal stroke
ENDING_SOON_S = 10  # the interval clock warns of the next step this long before it


class WorkoutRide:
    def __init__(self, workout: Workout, ftp: int | None = None) -> None:
        """`workout` has its targets in watts; with the rider's FTP, targets are also shown as % FTP."""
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

    def nudge(self, up: bool, at: float, trainer_step_percent: float = 0.0) -> None:
        """Up and down: the intensity in ERG, the resistance in resistance mode and in a free-ride step."""
        if self._in_erg and self.target_w(at) is not None:
            changed = self.intensity_percent + (1 if up else -1)
            self.intensity_percent = max(MIN_INTENSITY_PERCENT, min(MAX_INTENSITY_PERCENT, changed))
        else:
            resistance = nudged(Resistance(self._resistance_percent), up, trainer_step_percent)
            assert isinstance(resistance, Resistance)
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

    def target_w(self, at: float) -> int | None:
        """The current step's target, at the intensity; None in a free-ride step and once the workout is over."""
        moment = self._workout.at(self.elapsed_s(at))
        return None if moment is None or moment.target_w is None else self._scaled(moment.target_w)

    def in_target(self, at: float) -> bool | None:
        """Whether the 3 s average of the power shown is within 5% of the target; None without a target."""
        target_w = self.target_w(at)
        if target_w is None:
            return None
        recent = [watts for recorded_at, watts in self._power if recorded_at > at - IN_TARGET_WINDOW_S]
        return bool(recent) and abs(sum(recent) / len(recent) - target_w) <= target_w * IN_TARGET_MARGIN

    def done(self, at: float) -> bool:
        return self._workout.at(self.elapsed_s(at)) is None

    def wanted(self, at: float) -> Mode | None:
        """What the trainer should be doing; None once the workout is over."""
        if self.done(at):
            return None
        target_w = self.target_w(at)
        if not self._in_erg or target_w is None:
            return Resistance(self._resistance_percent)
        return Erg(target_w)

    def line(self, at: float) -> str:
        """Where the rider is in the workout, for example `Main set 2/4 · 250 W (105%) · next 3:00 at 130 W`."""
        moment = self._workout.at(self.elapsed_s(at))
        if moment is None:
            return "Workout done"
        where = " ".join(
            part
            for part in (moment.step.label, None if moment.repeat is None else "{}/{}".format(*moment.repeat))
            if part
        )
        match moment.step:
            case Ramp(end=end):
                target = f"{self._watts(self.target_w(at))} ramping to {self._scaled(_w(end))} W"
            case Steady():
                target = self._watts(self.target_w(at))
            case FreeRide():
                target = "free ride"
        parts = [where, target]
        if moment.next_step is not None:
            parts.append(f"next {clock(moment.next_step.duration_s)} {self._describe(moment.next_step)}")
        return " · ".join(part for part in parts if part)

    def interval_left_s(self, at: float) -> int | None:
        """Whole seconds left in the current step, rounded up; None once the workout is over."""
        moment = self._workout.at(self.elapsed_s(at))
        return None if moment is None else math.ceil(moment.time_left_s)

    def ending_soon(self, at: float) -> bool:
        """Whether the current step ends within ENDING_SOON_S, the last step included; paused or not."""
        left_s = self.interval_left_s(at)
        return left_s is not None and left_s <= ENDING_SOON_S

    @property
    def duration_s(self) -> int:
        return self._workout.duration_s

    def target_blocks(self) -> tuple[Block, ...]:
        """The workout's targets at the intensity, for the power chart; a free-ride step has none."""
        blocks = []
        for start_s, step in self._workout.timeline():
            end_s = start_s + step.duration_s
            match step:
                case Steady(target=target):
                    blocks.append(Block(start_s, end_s, self._scaled(_w(target)), self._scaled(_w(target))))
                case Ramp(start=start, end=end):
                    blocks.append(Block(start_s, end_s, self._scaled(_w(start)), self._scaled(_w(end))))
                case FreeRide():
                    pass
        return tuple(blocks)

    def states_line(self, at: float) -> str:
        """What sets the ride apart from just following the workout, for example `paused · intensity 99%`."""
        parts = []
        if self.paused(at):
            parts.append("paused")
        if self.intensity_percent != 100:
            parts.append(f"intensity {self.intensity_percent}%")
        return " · ".join(parts)

    def _watts(self, target_w: int | None) -> str:
        percent = "" if self._ftp is None or target_w is None else f" ({target_w / self._ftp * 100:.0f}%)"
        return f"{target_w} W{percent}"

    def _describe(self, step: Step) -> str:
        match step:
            case Steady(target=target):
                return f"at {self._scaled(_w(target))} W"
            case Ramp(start=start, end=end):
                return f"ramp {self._scaled(_w(start))}-{self._scaled(_w(end))} W"
            case FreeRide():
                return "free ride"

    def _scaled(self, target_w: float) -> int:
        return round(target_w * self.intensity_percent / 100)


def _w(target: Target) -> int:
    assert isinstance(target, Watts), "the workout is in watts"
    return target.watts


def clock(seconds: int) -> str:
    """`m:ss`, or `h:mm:ss` from an hour."""
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"
