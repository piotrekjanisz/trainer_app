"""Riding: what the trainer should be sent and what the rider sees, from the rider's keys, samples and time.

Pure: time comes in as `at` on every call, and trainer writes go out as data (`next_write`) and come back as
what the trainer took on (`write_finished`). No Bluetooth or screen here.
"""

from dataclasses import dataclass, replace
from typing import Literal

from trainer_app.riding.capabilities import Capabilities, Rejected
from trainer_app.riding.modes import Erg, Free, Mode, Resistance, nudged_erg, nudged_resistance
from trainer_app.riding.power_history import PowerHistory
from trainer_app.riding.power_match import Correction, Learning, PowerMatch
from trainer_app.riding.readings import Readings, Sample, Source
from trainer_app.riding.ride_clock import RideClock
from trainer_app.riding.scaled_workout import ScaledWorkout, WorkoutView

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
    shown: Sample  # each metric from its preferred source, or its fallback
    trainer_power_w: float | None  # beside the power meter's
    show_trainer_power: bool  # while the power meter is sending
    match: Learning | Correction | None  # None while switched off or without a power meter
    elapsed_s: float  # the workout clock: the time ridden
    stopped: bool  # the clock, which it also is before the first pedal stroke
    pedalling_starts_it: bool  # a stopped clock goes on by pedalling, rather than only with space
    target_w: int | None  # what the power is judged by: the step's target, in resistance mode too, or the rider's
    mean_power_w: float | None  # of the power shown, over the last 3 s
    in_target: bool  # that mean is within 5% of the target
    power_history: tuple[float | None, ...]  # that mean at each second of the clock; None where no power came in
    workout: WorkoutView  # also once it is over
    power_adjustable: bool  # whether nudge_power has anything to change right now
    resistance_adjustable: bool  # and nudge_resistance


@dataclass(frozen=True)
class _Choice:
    """How the rider rides the steps with a target, besides the intensity."""

    follows_erg: bool = True  # the workout's targets, rather than riding at the last resistance
    resistance_percent: float = 0.0  # the last resistance, which free-ride steps and Extensions are ridden at too

    @property
    def resistance(self) -> Resistance:
        return Resistance(self.resistance_percent)


@dataclass(frozen=True)
class _InFlight:
    """A write the trainer has not answered yet, and what it was sent for."""

    write: Write
    wanted: Mode
    choice: _Choice
    manual: bool  # sent in a step without a target


class RideControl:
    """The one owner of what the rider chose: following the workout in ERG or riding at a resistance, the last
    resistance, the intensity, and a target of their own in steps without one. What the workout asks for is worked out
    from that, and the trainer's answers correct it."""

    def __init__(self, at: float, workout: ScaledWorkout) -> None:
        self._clock = RideClock()
        self._workout = workout  # at the rider's intensity
        self._manual = False  # the current step has no target, and the rider is in manual control
        self._untouched = False  # the rider has chosen nothing since manual control began
        self._choice = _Choice()
        self._go_back_to = _Choice()  # when the trainer refuses the choice: the mode and resistance that last worked
        # What the workout last asked for. It is not asked again until it changes, or the rider does something (None).
        self._asked: Mode | None = None
        self._wanted: Mode = Free()
        self._confirmed: Mode = Free()  # the wanted mode, once the trainer took it on
        self._sent: Mode = Free()  # what the trainer was last sent
        self._connected = False
        self._resistance_step_percent = 0.0  # the trainer's own, once one has connected
        self._takes_power_targets = True  # until a trainer that does not has connected
        self._takes_resistance = True  # and the same
        self._writes = 0
        self._in_flight: _InFlight | None = None
        self._readings = Readings()
        self._power_history = PowerHistory()
        self._power_match = PowerMatch()
        self._catch_up(at)

    def record(self, source: Source, sample: Sample, at: float) -> None:
        """A sample from a trainer or sensor."""
        self._readings.record(source, sample, at)
        if sample.power_w is not None:
            self._power_history.record(source, sample.power_w, at)

    def tick(self, at: float) -> None:
        """About once a second: power match learns, the clock and the power history go on, and so does a workout."""
        trainer, meter = self._readings.latest(Source.TRAINER, at), self._readings.latest(Source.POWER_METER, at)
        self._power_match.record(at, self._confirmed, trainer, meter)
        shown = self._readings.shown(at)
        self._clock.record(at, shown.cadence_rpm, shown.cadence_age_s)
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
        """A target the rider typed; a resistance during a step with a target keeps the workout running, as guidance.

        Watts are for a step without a target: when it ended while the rider was typing, the workout's stand.
        """
        self._catch_up(at)
        if isinstance(mode, Resistance):
            self._set_resistance(mode, at)
        elif self._manual:
            self._want(mode)

    def erg(self, at: float) -> bool | Notice:
        """`e`: True when the rider is to be asked for watts; in a step with a target, follows it in ERG again."""
        self._catch_up(at)
        if not self._takes_power_targets:
            return Notice(NO_ERG_WORKOUT, "warning")
        if self._manual:
            return True
        if not self._choice.follows_erg and self._confirmed == Free():  # no answer yet tells what to go back to
            self._go_back_to = replace(self._go_back_to, follows_erg=False)
        self._choose(at, replace(self._choice, follows_erg=True))
        return False

    def nudge_power(self, up: bool, at: float) -> None:
        """Left and right: the intensity in a step with a target, in resistance mode too, or else the rider's watts."""
        self._catch_up(at)
        if not self._manual:
            self._workout = self._workout.nudged(up)
            self._catch_up(at)
        elif isinstance(self._wanted, Erg):
            self._want(nudged_erg(self._wanted, up))

    def nudge_resistance(self, up: bool, at: float) -> None:
        """Up and down: the resistance, in resistance mode."""
        self._catch_up(at)
        if isinstance(self._wanted, Resistance):
            self._set_resistance(nudged_resistance(self._choice.resistance, up, self._resistance_step_percent), at)

    def toggle_pause(self, at: float) -> None:
        """Space: pauses the clock, or resumes it."""
        self._clock.toggle(at)

    def trainer_connected(self, capabilities: Capabilities, at: float) -> Notice | None:
        """A trainer without ERG rides a workout's targets in resistance mode, at the last resistance."""
        self._connected = True
        resistance = capabilities.resistance
        self._resistance_step_percent = 0.0 if resistance is None else resistance.step_percent
        self._takes_resistance = resistance is not None
        self._takes_power_targets = capabilities.power is not None
        self._catch_up(at)
        if self._manual and (self._untouched or self._wanted == Free()):
            self._start_manual_control()
        workout_over = self._workout.over(self._clock.elapsed_s(at))
        if self._takes_power_targets or not self._choice.follows_erg or not self._workout.has_targets or workout_over:
            return None
        self._choose(at, replace(self._choice, follows_erg=False))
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
            # The trainer is already doing what the rider chose.
            if not self._manual:
                self._go_back_to = replace(self._go_back_to, follows_erg=self._choice.follows_erg)
            return None
        self._writes += 1
        write = Write(self._writes, target)
        self._in_flight = _InFlight(write, self._wanted, self._choice, self._manual)
        return write

    def write_finished(self, write: Write, applied: Mode | Rejected) -> Notice | None:
        """What the trainer took on for `write`: its target, clamped to the trainer's range, or a rejection.

        A rejected target falls back to the last one the trainer took on, unless the rider has moved on since. The
        rider's choice is corrected too, so what the trainer did not take on does not come back later.
        """
        sent = self._in_flight
        if sent is None or sent.write != write:
            return None
        self._in_flight = None
        standing = self._wanted == sent.wanted  # nothing newer is wanted
        if isinstance(applied, Rejected):
            self._refused(sent)
        else:
            self._sent = write.target
            self._confirmed = sent.wanted if applied == write.target else self._as_wanted(applied)
            # In manual control only a resistance tells: that resistance mode, chosen in the step before, works.
            if not sent.manual or (isinstance(applied, Resistance) and not sent.choice.follows_erg):
                self._go_back_to = replace(self._go_back_to, follows_erg=sent.choice.follows_erg)
            if isinstance(applied, Resistance):
                self._go_back_to = replace(self._go_back_to, resistance_percent=applied.percent)
                if sent.wanted == self._choice.resistance:
                    self._choice = replace(self._choice, resistance_percent=applied.percent)
        if standing:
            self._wanted = self._confirmed
            if isinstance(applied, Rejected) and self._manual:
                self._go_back_in_manual_control(sent.wanted)
        return Notice(applied.reason, "error") if isinstance(applied, Rejected) else None

    def view(self, at: float) -> View:
        """As of `at`: a step or a workout is over as soon as its time is, without waiting for the next tick."""
        self._catch_up(at)
        elapsed_s = self._clock.elapsed_s(at)
        mean_w, target_w = self._mean_power_w(at), self._target_w(elapsed_s)
        return View(
            wanted=self._wanted,
            shown=self._readings.shown(at),
            trainer_power_w=self._readings.latest(Source.TRAINER, at).power_w,
            show_trainer_power=self._meter_sending(at),
            match=self._power_match.reading() if self._meter_sending(at) else None,
            elapsed_s=elapsed_s,
            stopped=self._clock.stopped(at),
            pedalling_starts_it=self._clock.pedalling_starts_it(at),
            target_w=target_w,
            mean_power_w=mean_w,
            in_target=mean_w is not None
            and target_w is not None
            and abs(mean_w - target_w) <= target_w * IN_TARGET_MARGIN,
            power_history=self._power_history.points,
            workout=self._workout.view(elapsed_s),
            power_adjustable=not self._manual or isinstance(self._wanted, Erg),
            resistance_adjustable=isinstance(self._wanted, Resistance),
        )

    def _target_w(self, elapsed_s: float) -> int | None:
        if not self._manual:
            return self._workout.target_w(elapsed_s)
        return self._wanted.watts if isinstance(self._wanted, Erg) else None

    def _catch_up(self, at: float) -> None:
        """Moves on to where the clock is in the workout.

        In steps with a target, wants what the workout asks for now whenever that is something new. Steps without one,
        Extensions included, start at the rider's last resistance; what the rider then chooses holds until the next
        step with a target.
        """
        target_w = self._workout.target_w(self._clock.elapsed_s(at))
        if target_w is None:
            if not self._manual:
                self._manual = True
                self._asked = None
                self._start_manual_control()
            return
        self._manual = False
        asked = Erg(target_w) if self._choice.follows_erg else self._choice.resistance
        if asked != self._asked:
            self._asked = self._wanted = asked

    def _start_manual_control(self) -> None:
        """At the last resistance. A trainer without resistance control is not sent one the rider did not ask for: it
        keeps its watts, if it has any."""
        self._untouched = True
        if self._takes_resistance:
            self._wanted = self._choice.resistance
        elif not isinstance(self._wanted, Erg):
            self._wanted = self._confirmed

    def _want(self, mode: Erg | Resistance) -> None:
        """The rider's own, in manual control."""
        self._untouched = False
        self._wanted = mode

    def _set_resistance(self, resistance: Resistance, at: float) -> None:
        """The rider's; during a step with a target, it puts the workout in resistance mode too."""
        if self._manual:
            self._choice = replace(self._choice, resistance_percent=resistance.percent)
            self._want(resistance)
        else:
            self._choose(at, _Choice(follows_erg=False, resistance_percent=resistance.percent))

    def _choose(self, at: float, choice: _Choice) -> None:
        """How the rider rides the steps with a target; asked of the trainer even when it was just refused."""
        self._choice = choice
        self._asked = None
        self._catch_up(at)

    def _refused(self, sent: _InFlight) -> None:
        """Takes back the choice the trainer refused, so that the ride goes back to what it was doing.

        What the workout then asks for is sent next, unless it is what was just refused.
        """
        if isinstance(sent.wanted, Erg):
            if self._choice.follows_erg and sent.choice.follows_erg and not sent.manual:
                # Back to resistance mode after `e`; still in ERG when only a new step's target was refused.
                self._choice = replace(self._choice, follows_erg=self._go_back_to.follows_erg)
        elif sent.wanted == self._choice.resistance:
            self._choice = replace(self._choice, resistance_percent=self._go_back_to.resistance_percent)
            if not self._choice.follows_erg and self._takes_power_targets:
                # In manual control the trainer may simply be at the rider's own watts, which tells nothing.
                never_in_resistance_mode = not sent.manual and not isinstance(self._confirmed, Resistance)
                follows_erg = self._go_back_to.follows_erg or never_in_resistance_mode
                self._choice = replace(self._choice, follows_erg=follows_erg)
                self._go_back_to = replace(self._go_back_to, follows_erg=follows_erg)

    def _go_back_in_manual_control(self, refused: Mode) -> None:
        """To the last resistance rather than to what the trainer last took on, when that is nothing, or the target of
        a step that is over."""
        nothing_of_the_riders = self._untouched or self._confirmed == Free()
        if nothing_of_the_riders and self._takes_resistance and self._choice.resistance != refused:
            self._wanted = self._choice.resistance
        else:
            self._untouched = False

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
