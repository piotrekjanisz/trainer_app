"""Riding: what the trainer should be sent and what the rider sees, from the rider's keys, samples and time.

Pure: time comes in as `at` on every call, and trainer writes go out as data (`next_write`) and come back as
what the trainer took on (`write_finished`). No Bluetooth or screen here.
"""

from collections import deque
from dataclasses import dataclass
from typing import Literal

from trainer_app.modes import Erg, Free, Mode, Resistance, nudged_erg, nudged_resistance
from trainer_app.power_history import PowerHistory
from trainer_app.power_match import Correction, Learning, PowerMatch
from trainer_app.readings import Readings, Sample, Source
from trainer_app.ride_clock import RideClock
from trainer_app.trainer import Capabilities, Rejected
from trainer_app.workout import Workout
from trainer_app.workout_ride import WorkoutRide, WorkoutView

POWER_GRAPH_POINTS = 240
IN_TARGET_MARGIN = 0.05
NO_ERG_WORKOUT = "This trainer does not accept power targets (no ERG over FTMS): set the resistance with r, up and down"


@dataclass(frozen=True)
class Write:
    """A target for the trainer; hand it back to `write_finished` with what the trainer took on."""

    id: int
    target: Mode


@dataclass(frozen=True)
class Notice:
    """Something to tell the rider."""

    text: str
    severity: Literal["warning", "error"]


@dataclass(frozen=True)
class View:
    """The facts of the ride; what to show of them, and in what words, is the front end's choice."""

    wanted: Mode
    pending: bool  # the trainer has not taken `wanted` on yet
    matched: bool  # power match is correcting an ERG target; never without a trainer
    shown: Sample  # each metric from its preferred source, or its fallback
    trainer_power_w: float | None  # TRAINER W, beside the power meter's
    show_trainer_power: bool  # while the power meter is sending
    power_graph: tuple[float, ...]  # the power shown, oldest first
    match: Learning | Correction | None  # the MATCH metric; None hides it
    elapsed_s: float  # the ride's clock: the time ridden
    stopped: bool  # the clock, which it also is before the first pedal stroke
    pedalling_starts_it: bool  # a stopped clock goes on by pedalling, rather than only with space
    target_w: int | None  # what the power is judged by: the workout's target, in resistance mode too, or the rider's
    mean_power_w: float | None  # of the power shown, over the last 3 s
    in_target: bool  # that mean is within 5% of the target
    power_history: tuple[float | None, ...]  # that mean at each second of the clock; None where no power came in
    workout: WorkoutView | None  # also once it is over; None without one
    power_adjustable: bool  # whether nudge_power has anything to change right now
    resistance_adjustable: bool  # and nudge_resistance


class RideControl:
    def __init__(self, at: float, workout: Workout | None = None, ftp: int | None = None) -> None:
        """`workout` is in watts; with the rider's FTP, its view also has targets as % FTP, and power zones."""
        self._clock = RideClock()
        self._workout = None if workout is None else WorkoutRide(workout, ftp)
        self._workout_over = False  # Extensions are ridden, with the rider in manual control
        self._wanted: Mode = Free() if self._workout is None else self._workout.wanted(0) or Free()
        self._ride_wanted = self._wanted  # what the workout last asked for; a clamped target is not asked for again
        self._confirmed: Mode = Free()  # the wanted mode, once the trainer took it on
        self._sent: Mode = Free()  # what the trainer was last sent
        self._connected = False
        self._resistance_step_percent = 0.0  # the trainer's own, once one has connected
        self._takes_power_targets = True  # until a trainer that does not has connected
        self._writes = 0
        self._in_flight: tuple[Write, Mode] | None = None  # and the wanted mode it was sent for
        self._readings = Readings()
        self._power_history = PowerHistory()
        self._power_match = PowerMatch()
        self._power_graph = deque([0.0] * POWER_GRAPH_POINTS, maxlen=POWER_GRAPH_POINTS)

    def record(self, source: Source, sample: Sample, at: float) -> None:
        """A sample from a trainer or sensor."""
        self._readings.record(source, sample, at)
        if sample.power_w is not None:
            self._power_history.record(source, sample.power_w, at)
        shown_w = self._readings.shown(at).power_w
        if source is self._power_source(at) and shown_w is not None:  # one point per sample of the power shown
            self._power_graph.append(shown_w)

    def tick(self, at: float) -> None:
        """About once a second: power match learns, the clock and the power history go on, and so does a workout."""
        trainer, meter = self._readings.latest(Source.TRAINER, at), self._readings.latest(Source.POWER_METER, at)
        self._power_match.record(at, self._confirmed, trainer, meter)
        self._clock.record(at, self._readings.shown(at).cadence_rpm)
        if not self._clock.stopped(at):
            self._power_history.reach(self._clock.elapsed_s(at), self._mean_power_w(at))
        self._catch_up(at)

    def toggle_power_match(self) -> None:
        self._power_match.toggle()

    def device_swapped(self, source: Source) -> None:
        """Another trainer or power meter starts power match afresh: the correction ratio belongs to the pair."""
        if source in (Source.TRAINER, Source.POWER_METER):
            self._power_match = PowerMatch(on=self._power_match.on)

    def target(self, mode: Erg | Resistance, at: float) -> None:
        """A target the rider typed; resistance during a workout keeps the workout running, as guidance."""
        ride = self._catch_up(at)
        if ride is not None and isinstance(mode, Resistance):
            ride.ride_resistance(mode.percent)
            self._follow(ride, at, rider=True)
        else:
            self._wanted = mode

    def erg(self, at: float) -> bool | Notice:
        """`e`: True when the rider is to be asked for watts; during a workout, follows it in ERG again."""
        ride = self._catch_up(at)
        if ride is None:
            return True
        if not self._takes_power_targets:
            return Notice(NO_ERG_WORKOUT, "warning")
        ride.follow_in_erg()
        self._follow(ride, at, rider=True)
        return False

    def nudge_power(self, up: bool, at: float) -> None:
        """Left and right: the watts in ERG, or during a workout the intensity, in resistance mode too."""
        ride = self._catch_up(at)
        if ride is not None:
            ride.nudge_intensity(up)
            self._follow(ride, at)
        elif isinstance(self._wanted, Erg):
            self._wanted = nudged_erg(self._wanted, up)

    def nudge_resistance(self, up: bool, at: float) -> None:
        """Up and down: the resistance, in resistance mode or a free-ride step."""
        ride = self._catch_up(at)
        if not isinstance(self._wanted, Resistance):
            return
        if ride is None:
            self._wanted = nudged_resistance(self._wanted, up, self._resistance_step_percent)
        else:
            ride.nudge_resistance(up, self._resistance_step_percent)
            self._follow(ride, at, rider=True)

    def toggle_pause(self, at: float) -> None:
        """Space: pauses the clock, or resumes it."""
        self._clock.toggle(at)

    def trainer_connected(self, capabilities: Capabilities, at: float) -> Notice | None:
        """A trainer without ERG rides an ERG workout in resistance mode, at the rider's resistance."""
        self._connected = True
        resistance = capabilities.resistance
        self._resistance_step_percent = 0.0 if resistance is None else resistance.step_percent
        self._takes_power_targets = capabilities.power is not None
        ride = self._catch_up(at)
        if ride is None or not ride.follows_erg or self._takes_power_targets:
            return None
        ride.ride_resistance(self._wanted.percent if isinstance(self._wanted, Resistance) else 0.0)
        self._follow(ride, at, rider=True)
        return Notice(NO_ERG_WORKOUT, "warning")

    def trainer_lost(self) -> None:
        """The trainer dropped: the next one to connect is sent the target afresh, and a write still out is void."""
        self._connected = False
        self._in_flight = None
        self._confirmed = self._sent = Free()

    def next_write(self, at: float) -> Write | None:
        """The target to send the trainer now, if any: one at a time, and always the latest.

        Ask after a tick, a key or a finished write, not after every sample: in ERG, asking lets power match move its
        correction on (ADR 0002), at most every 30 s.
        """
        if not self._connected or self._in_flight is not None:
            return None
        self._catch_up(at)
        target = self._trainer_target(at)
        if (self._wanted, target) == (self._confirmed, self._sent):
            return None
        self._writes += 1
        write = Write(self._writes, target)
        self._in_flight = (write, self._wanted)
        return write

    def write_finished(self, write: Write, applied: Mode | Rejected) -> Notice | None:
        """What the trainer took on for `write`: its target, clamped to the trainer's range, or a rejection.

        A rejected target falls back to the last one the trainer took on, unless the rider has moved on since.
        """
        if self._in_flight is None or self._in_flight[0] != write:
            return None
        wanted = self._in_flight[1]
        self._in_flight = None
        notice = None
        if isinstance(applied, Rejected):
            notice = Notice(applied.reason, "error")
        else:
            self._sent = write.target
            self._confirmed = wanted if applied == write.target else self._as_wanted(applied)
        if self._wanted == wanted:
            self._wanted = self._confirmed
        return notice

    def view(self, at: float) -> View:
        """As of `at`: a step or a workout is over as soon as its time is, without waiting for the next tick."""
        ride = self._catch_up(at)
        elapsed_s = self._clock.elapsed_s(at)
        mean_w, target_w = self._mean_power_w(at), self._target_w(ride, elapsed_s)
        return View(
            wanted=self._wanted,
            pending=self._wanted != self._confirmed,
            matched=self._connected and isinstance(self._wanted, Erg) and self._power_match.matched,
            shown=self._readings.shown(at),
            trainer_power_w=self._readings.latest(Source.TRAINER, at).power_w,
            show_trainer_power=self._meter_sending(at),
            power_graph=tuple(self._power_graph),
            match=self._power_match.reading(),
            elapsed_s=elapsed_s,
            stopped=self._clock.stopped(at),
            pedalling_starts_it=self._clock.pedalling_starts_it(at),
            target_w=target_w,
            mean_power_w=mean_w,
            in_target=mean_w is not None
            and target_w is not None
            and abs(mean_w - target_w) <= target_w * IN_TARGET_MARGIN,
            power_history=self._power_history.points,
            workout=None if self._workout is None else self._workout.view(elapsed_s),
            power_adjustable=ride is not None or isinstance(self._wanted, Erg),
            resistance_adjustable=isinstance(self._wanted, Resistance),
        )

    def _target_w(self, ride: WorkoutRide | None, elapsed_s: float) -> int | None:
        if ride is not None:
            return ride.target_w(elapsed_s)
        return self._wanted.watts if isinstance(self._wanted, Erg) else None

    def _catch_up(self, at: float) -> WorkoutRide | None:
        """Moves on to where the clock is in the workout; the workout, while it is still running.

        Once it is over, Extensions start at the rider's last resistance, and the rider is in manual control.
        """
        if self._workout is None or self._workout_over:
            return None
        if self._workout.wanted(self._clock.elapsed_s(at)) is None:
            self._workout_over = True
            self._wanted = Resistance(self._workout.resistance_percent)
            return None
        self._follow(self._workout, at)
        return self._workout

    def _follow(self, ride: WorkoutRide, at: float, rider: bool = False) -> None:
        """Wants what the workout asks for now: whenever it asks for something new, and after any of the rider's keys."""
        wanted = ride.wanted(self._clock.elapsed_s(at))
        if wanted is not None and (rider or wanted != self._ride_wanted):
            self._wanted = self._ride_wanted = wanted

    def _trainer_target(self, at: float) -> Mode:
        """The wanted mode, corrected by power match in ERG."""
        if isinstance(self._wanted, Erg):
            return Erg(self._power_match.target(self._wanted, at))
        return self._wanted

    def _as_wanted(self, applied: Mode) -> Mode:
        """What a target the trainer took on means for the rider: in ERG, the watts the power meter will read."""
        return Erg(self._power_match.wanted_for(applied.watts)) if isinstance(applied, Erg) else applied

    def _meter_sending(self, at: float) -> bool:
        return self._readings.latest(Source.POWER_METER, at).power_w is not None

    def _power_source(self, at: float) -> Source:
        """Whose power is shown."""
        return Source.POWER_METER if self._meter_sending(at) else Source.TRAINER

    def _mean_power_w(self, at: float) -> float | None:
        return self._power_history.mean_w(self._power_source(at), at)
