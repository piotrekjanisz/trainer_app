"""Riding: what the trainer should be sent and what the rider sees, from the rider's keys, samples and time.

Pure: time comes in as `at` on every call, and trainer writes go out as data (`next_write`) and come back as
what the trainer took on (`write_finished`). No Bluetooth or screen here.
"""

from dataclasses import dataclass
from typing import Literal

from trainer_app.modes import Erg, Free, Mode, Resistance, describe, nudged
from trainer_app.power_chart import ROLLING_S, Chart, PowerLine, PowerWindow, y_max
from trainer_app.power_match import Correction, Learning, PowerMatch
from trainer_app.readings import Readings, Sample, Source
from trainer_app.trainer import Capabilities, Rejected
from trainer_app.workout import Workout
from trainer_app.workout_ride import IN_TARGET_WINDOW_S, WorkoutRide, clock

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
class WorkoutView:
    states_line: str  # "paused · intensity 102%"
    target_w: int | None  # TARGET W; None in a free-ride step
    in_target: bool
    interval_left: str  # "0:04", or "--" once the workout is over
    ending_soon: bool  # the interval clock warns of the next step
    elapsed: str  # the workout clock
    duration: str  # the workout's whole length, as a clock: "1:00:00"


@dataclass(frozen=True)
class View:
    target_line: str  # "Target: ERG 200 W · matched ...", a workout line, or "Workout done"
    shown: Sample  # each metric from its preferred source, or its fallback
    trainer_power_w: float | None  # TRAINER W, beside the power meter's
    show_trainer_power: bool  # while the power meter is sending
    match: Learning | Correction | None  # the MATCH metric; None hides it
    workout: WorkoutView | None  # None while no workout is running
    chart: Chart


class RideControl:
    def __init__(self, at: float, workout: Workout | None = None, ftp: int | None = None) -> None:
        """`workout` is in watts; with the rider's FTP, its targets are also shown as % FTP."""
        self._ride = None if workout is None else WorkoutRide(workout, ftp)  # None again once it is over
        self._wanted: Mode = Free() if self._ride is None else self._ride.wanted(at) or Free()
        self._ride_wanted = self._wanted  # what the workout last asked for; a clamped target is not asked for again
        self._workout_done = False  # shown until the rider picks a target of their own
        self._confirmed: Mode = Free()  # the wanted mode, once the trainer took it on
        self._sent: Mode = Free()  # what the trainer was last sent
        self._connected = False
        self._resistance_step_percent = 0.0  # the trainer's own, once one has connected
        self._takes_power_targets = True  # until a trainer that does not has connected
        self._writes = 0
        self._in_flight: tuple[Write, Mode] | None = None  # and the wanted mode it was sent for
        self._readings = Readings()
        self._power_match = PowerMatch()
        self._chart_power = PowerWindow(IN_TARGET_WINDOW_S)  # the power line is smoothed as in-target is judged
        self._started_at = at
        self._rolling_line = PowerLine(keep_s=ROLLING_S)  # on the time since the start, without a workout or after it
        self._workout_line = PowerLine()  # on the workout clock
        self._workout_peak_w = 0.0  # the highest target or power the workout's chart has had: its y axis only grows

    def record(self, source: Source, sample: Sample, at: float) -> None:
        """A sample from a trainer or sensor."""
        self._readings.record(source, sample, at)
        power_source = Source.POWER_METER if self._meter_sending(at) else Source.TRAINER
        shown_w = self._readings.shown(at).power_w
        if source is power_source and shown_w is not None:  # the power shown, for the power chart
            self._chart_power.record(at, shown_w)
        self._follow_chart(at)

    def tick(self, at: float) -> None:
        """About once a second: power match learns, and a workout moves on."""
        trainer, meter = self._readings.latest(Source.TRAINER, at), self._readings.latest(Source.POWER_METER, at)
        self._power_match.record(at, self._confirmed, trainer, meter)
        if self._ride is not None:
            self._ride.record(at, self._readings.shown(at))
            self._follow_ride(at)
        self._follow_chart(at)

    def _follow_chart(self, at: float) -> None:
        self._rolling_line.follow(at - self._started_at, self._chart_power.average(at))
        if self._ride is not None:
            self._workout_line.follow(self._ride.elapsed_s(at), self._chart_power.average(at))
            targets_w = (watts for block in self._ride.target_blocks() for watts in (block.start_w, block.end_w))
            self._workout_peak_w = max(self._workout_peak_w, self._workout_line.peak_w, *targets_w)

    def toggle_power_match(self) -> None:
        self._power_match.toggle()

    def device_swapped(self, source: Source) -> None:
        """Another trainer or power meter starts power match afresh: the correction ratio belongs to the pair."""
        if source in (Source.TRAINER, Source.POWER_METER):
            self._power_match = PowerMatch(on=self._power_match.on)

    def target(self, mode: Erg | Resistance, at: float) -> None:
        """A target the rider typed; resistance during a workout keeps the workout running, as guidance."""
        if self._ride is not None and isinstance(mode, Resistance):
            self._ride.ride_resistance(mode.percent)
            self._follow_ride(at, rider=True)
        else:
            self._want(mode)

    def erg(self, at: float) -> bool | Notice:
        """`e`: True when the rider is to be asked for watts; during a workout, follows it in ERG again."""
        if self._ride is None:
            return True
        if not self._takes_power_targets:
            return Notice(NO_ERG_WORKOUT, "warning")
        self._ride.follow_in_erg()
        self._follow_ride(at, rider=True)
        return False

    def nudge(self, up: bool, at: float) -> Notice | None:
        """Up and down: the target, or during a workout the intensity in ERG and the resistance otherwise."""
        if self._ride is not None:
            self._ride.nudge(up, at, self._resistance_step_percent)
            self._follow_ride(at, rider=True)
            self._follow_chart(at)
            return None
        target = nudged(self._wanted, up, self._resistance_step_percent)
        if target is None:
            return Notice("Pick a mode first: e for ERG, r for resistance", "warning")
        self._want(target)
        return None

    def toggle_pause(self, at: float) -> None:
        """Space: pauses the workout clock, or resumes it; nothing without a workout."""
        if self._ride is not None:
            self._ride.toggle_pause(at)

    def trainer_connected(self, capabilities: Capabilities, at: float) -> Notice | None:
        """A trainer without ERG rides an ERG workout in resistance mode, at the rider's resistance."""
        self._connected = True
        resistance = capabilities.resistance
        self._resistance_step_percent = 0.0 if resistance is None else resistance.step_percent
        self._takes_power_targets = capabilities.power is not None
        if self._ride is None or not self._ride.follows_erg or self._takes_power_targets:
            return None
        self._ride.ride_resistance(self._wanted.percent if isinstance(self._wanted, Resistance) else 0.0)
        self._follow_ride(at, rider=True)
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
        return View(
            target_line=self._target_line(at),
            shown=self._readings.shown(at),
            trainer_power_w=self._readings.latest(Source.TRAINER, at).power_w,
            show_trainer_power=self._meter_sending(at),
            match=self._power_match.reading(),
            workout=None if self._ride is None else self._workout_view(self._ride, at),
            chart=self._chart(at),
        )

    def _chart(self, at: float) -> Chart:
        ride = self._ride
        if ride is None:
            x_min = max(0, int(at - self._started_at) - ROLLING_S)
            line = self._rolling_line
            return Chart(x_min, x_min + ROLLING_S, (), line.points, now=None, y_max=y_max(line.peak_w))
        return Chart(
            0,
            ride.duration_s,
            ride.target_blocks(),
            self._workout_line.points,
            now=int(ride.elapsed_s(at)),
            y_max=y_max(self._workout_peak_w),
        )

    def _target_line(self, at: float) -> str:
        matched = " · matched" if isinstance(self._wanted, Erg) and self._power_match.matched else ""
        if self._ride is not None:
            resistance = f" · {describe(self._wanted)}" if isinstance(self._wanted, Resistance) else ""
            return f"{self._ride.line(at)}{matched}{resistance}"
        if self._workout_done:
            return "Workout done"
        pending = "" if self._wanted == self._confirmed else " ..."
        return f"Target: {describe(self._wanted)}{matched}{pending}"

    @staticmethod
    def _workout_view(ride: WorkoutRide, at: float) -> WorkoutView:
        interval_left_s = ride.interval_left_s(at)
        return WorkoutView(
            states_line=ride.states_line(at),
            target_w=ride.target_w(at),
            in_target=bool(ride.in_target(at)),
            interval_left="--" if interval_left_s is None else clock(interval_left_s),
            ending_soon=ride.ending_soon(at),
            elapsed=clock(int(ride.elapsed_s(at))),
            duration=clock(ride.duration_s),
        )

    def _want(self, mode: Mode) -> None:
        self._wanted = mode
        self._workout_done = False

    def _follow_ride(self, at: float, rider: bool = False) -> None:
        """Wants what the workout asks for now: whenever it asks for something new, and after any of the rider's keys."""
        assert self._ride is not None
        wanted = self._ride.wanted(at)
        if wanted is None:  # the last target stays, and the rider is back in manual control
            self._ride, self._workout_done = None, True
        elif rider or wanted != self._ride_wanted:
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
