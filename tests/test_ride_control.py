from collections.abc import Collection

import pytest
from fakes import FREE_RIDE

from trainer_app.riding.capabilities import Capabilities, PowerRange, Rejected, ResistanceRange
from trainer_app.riding.modes import Erg, Free, Mode, Resistance
from trainer_app.riding.power_match import Correction, Learning, Level
from trainer_app.riding.readings import Sample, Source
from trainer_app.riding.ride_control import NO_ERG_WORKOUT, Notice, RideControl, Write
from trainer_app.riding.scaled_workout import ScaledWorkout, WorkoutView
from trainer_app.workouts.workout import DEFAULT_RIDE, FreeRide, Ramp, Steady, Watts, Workout

TRAINER = Capabilities(resistance=ResistanceRange(0, 200, 1), power=PowerRange(0, 900))


def _applied(target: Mode, capabilities: Capabilities, rejected: Collection[type[Mode]]) -> Mode | Rejected:
    """What a trainer with these capabilities takes on: the target clamped to its range."""
    if type(target) in rejected:
        return Rejected(f"Trainer rejected {target}")
    match target:
        case Erg(watts) if capabilities.power is not None:
            return Erg(capabilities.power.clamp(watts))
        case Resistance(percent) if capabilities.resistance is not None:
            resistance = capabilities.resistance
            return Resistance(resistance.percent_of(resistance.tenths_at(percent)))
        case Free():
            return target
    return Rejected(f"No {type(target).__name__} on this trainer")


def _settle(
    control: RideControl, at: float, capabilities: Capabilities = TRAINER, rejected: Collection[type[Mode]] = ()
) -> list[Mode]:
    """Plays the trainer: takes each write the control hands out, until it has none left. Returns the targets."""
    written = []
    while (write := control.next_write(at)) is not None:
        written.append(write.target)
        control.write_finished(write, _applied(write.target, capabilities, rejected))
    return written


def _wanted(control: RideControl, at: float) -> Mode:
    return control.view(at).wanted


def _workout(control: RideControl, at: float) -> WorkoutView:
    return control.view(at).workout


def test_a_typed_target_goes_to_the_trainer_once_connected_and_shows_once_the_trainer_has_taken_it() -> None:
    control = RideControl(at=0, workout=FREE_RIDE)
    control.target(Erg(200), at=0)
    assert control.next_write(0) is None  # no trainer yet
    assert _wanted(control, 0) == Erg(200)
    control.trainer_connected(TRAINER, at=0)
    assert _settle(control, 0) == [Erg(200)]
    assert _wanted(control, 0) == Erg(200)


def _connected(at: float = 0, capabilities: Capabilities = TRAINER, workout: Workout = DEFAULT_RIDE) -> RideControl:
    control = RideControl(at=at, workout=ScaledWorkout(workout))
    control.trainer_connected(capabilities, at=at)
    return control


def test_one_write_at_a_time_and_a_change_made_while_it_is_out_is_sent_next() -> None:
    control = _connected()
    control.target(Erg(200), at=0)
    first = control.next_write(0)
    assert first is not None
    control.nudge_power(up=True, at=0)
    control.nudge_power(up=True, at=0)
    assert control.next_write(0) is None
    control.write_finished(first, Erg(200))
    assert _settle(control, 0) == [Erg(210)]
    assert _wanted(control, 0) == Erg(210)


def _adjustable(control: RideControl, at: float) -> tuple[bool, bool]:
    """Whether the power and the resistance can be changed right now: the pairs of keys to show."""
    view = control.view(at)
    return view.power_adjustable, view.resistance_adjustable


def test_in_erg_the_power_moves_by_5_w_and_there_is_no_resistance_to_change() -> None:
    control = _connected()
    control.target(Erg(200), at=0)
    assert _adjustable(control, 0) == (True, False)
    control.nudge_power(up=True, at=0)
    assert _settle(control, 0) == [Erg(205)]
    control.nudge_power(up=False, at=0)
    control.nudge_power(up=False, at=0)
    assert _settle(control, 0) == [Erg(195)]
    control.nudge_resistance(up=True, at=0)
    assert _settle(control, 0) == []
    assert _wanted(control, 0) == Erg(195)


def test_in_resistance_mode_the_resistance_moves_by_1_percent_and_there_is_no_power_to_change() -> None:
    control = _connected()
    control.target(Resistance(50), at=0)
    assert _adjustable(control, 0) == (False, True)
    control.nudge_resistance(up=True, at=0)
    assert _settle(control, 0) == [Resistance(51)]
    control.nudge_resistance(up=False, at=0)
    control.nudge_resistance(up=False, at=0)
    assert _settle(control, 0) == [Resistance(49)]
    control.nudge_power(up=True, at=0)
    assert _settle(control, 0) == []
    assert _wanted(control, 0) == Resistance(49)


def test_the_resistance_moves_by_the_trainers_own_step_when_that_is_more_than_1_percent() -> None:
    coarse = Capabilities(resistance=ResistanceRange(0, 200, 5), power=PowerRange(0, 900))  # 2.5% steps
    control = _connected(capabilities=coarse)
    control.target(Resistance(50), at=0)
    control.nudge_resistance(up=True, at=0)
    assert _settle(control, 0, coarse) == [Resistance(52.5)]


def test_a_target_beyond_the_trainers_range_shows_as_the_trainer_clamped_it() -> None:
    control = _connected()
    control.target(Erg(9999), at=0)
    _settle(control, 0)
    assert _wanted(control, 0) == Erg(900)


def test_a_rejected_target_falls_back_to_the_last_accepted_one_saying_why() -> None:
    control = _connected()
    control.target(Erg(150), at=0)
    _settle(control, 0)
    control.target(Resistance(40), at=0)
    write = control.next_write(0)
    assert write is not None
    notice = control.write_finished(write, Rejected("Trainer rejected resistance 40%: FAILED"))
    assert notice == Notice("Trainer rejected resistance 40%: FAILED", "error")
    assert _wanted(control, 0) == Erg(150)
    assert _settle(control, 0) == []


def test_the_default_ride_starts_at_no_resistance_which_up_and_down_change_at_once() -> None:
    control = _connected()
    assert _settle(control, 0) == [Resistance(0)]
    assert _adjustable(control, 0) == (False, True)
    control.nudge_resistance(up=True, at=0)
    assert _settle(control, 0) == [Resistance(1)]


def test_a_reconnected_trainer_is_sent_the_target_again() -> None:
    control = _connected()
    control.target(Erg(200), at=0)
    _settle(control, 0)
    control.trainer_lost()
    assert control.next_write(1) is None
    control.trainer_connected(TRAINER, at=2)
    assert _settle(control, 2) == [Erg(200)]
    assert _wanted(control, 2) == Erg(200)


def test_the_answer_to_a_write_out_when_the_trainer_dropped_is_ignored() -> None:
    control = _connected()
    control.target(Erg(200), at=0)
    lost = control.next_write(0)
    assert lost is not None
    control.trainer_lost()
    control.trainer_connected(TRAINER, at=1)
    resent = control.next_write(1)
    control.write_finished(lost, Rejected("too late"))
    assert resent is not None and resent.target == Erg(200)
    control.write_finished(resent, Erg(200))
    assert _wanted(control, 1) == Erg(200)


def test_the_power_meter_gives_power_and_cadence_with_the_trainers_power_beside_it_until_it_goes_quiet() -> None:
    control = _connected()
    control.record(Source.TRAINER, Sample(power_w=200, cadence_rpm=80, heart_rate_bpm=120), at=0)
    view = control.view(0)
    assert (view.shown, view.show_trainer_power) == (Sample(200, 80, 120), False)
    control.record(Source.POWER_METER, Sample(power_w=231, cadence_rpm=70), at=0)
    view = control.view(1)
    assert (view.shown, view.trainer_power_w, view.show_trainer_power) == (Sample(231, 70, 120), 200, True)
    control.record(Source.TRAINER, Sample(power_w=205, cadence_rpm=81), at=3.5)
    view = control.view(4)  # the power meter is stale 3 s after its last sample
    assert (view.shown, view.show_trainer_power) == (Sample(205, 81, None), False)


class Bike:
    """A trainer that holds the last ERG target it took on, and a power meter that reads `share` of its power."""

    def __init__(self, control: RideControl, share: float | None = None, capabilities: Capabilities = TRAINER) -> None:
        self.control = control
        self.share = share
        self.capabilities = capabilities
        self.rejected: Collection[type[Mode]] = ()  # kinds of target it refuses, whatever its capabilities say
        self.written: list[Mode] = []
        self._trainer_w = 0

    def ride(self, from_s: int, to_s: int, cadence_rpm: float = 90) -> None:
        """One second at a time, as the app does: samples from both, a tick, then the trainer's writes."""
        for at in range(from_s, to_s + 1):
            self.control.record(Source.TRAINER, Sample(power_w=self._trainer_w, cadence_rpm=cadence_rpm), at)
            if self.share is not None:
                meter = Sample(power_w=self._trainer_w * self.share, cadence_rpm=cadence_rpm)
                self.control.record(Source.POWER_METER, meter, at)
            self.control.tick(at)
            self.settle(at)

    def settle(self, at: float) -> None:
        for target in _settle(self.control, at, self.capabilities, self.rejected):
            self.written.append(target)
            applied = _applied(target, self.capabilities, self.rejected)
            if isinstance(applied, Erg):
                self._trainer_w = applied.watts


def test_with_a_power_meter_erg_holds_the_wanted_watts_as_the_power_meter_reads_them() -> None:
    control = _connected()
    bike = Bike(control, share=0.97)
    control.target(Erg(200), at=0)
    bike.ride(0, 30)
    assert control.view(30).match == Learning()
    bike.ride(31, 80)  # the first ratio comes after 60 s of usable riding, from 10 s after the target was set
    assert bike.written == [Erg(200), Erg(206)]  # 200 / 0.97
    view = control.view(80)
    assert (view.wanted, view.match) == (Erg(200), Correction(-3.0, Level.OK))


def test_m_switches_power_match_off_and_on() -> None:
    control = _connected()
    bike = Bike(control, share=0.97)
    control.target(Erg(200), at=0)
    bike.ride(0, 80)
    control.toggle_power_match()
    bike.ride(81, 81)
    view = control.view(81)
    assert (bike.written[-1], view.wanted, view.match) == (Erg(200), Erg(200), None)
    control.toggle_power_match()
    bike.ride(82, 82)
    view = control.view(82)
    assert (bike.written[-1], view.wanted) == (Erg(206), Erg(200))


def test_a_power_meter_far_off_the_trainer_shows_an_error_and_is_not_followed() -> None:
    control = _connected()
    bike = Bike(control, share=1.5)
    control.target(Erg(200), at=0)
    bike.ride(0, 80)
    view = control.view(80)
    assert (bike.written, view.wanted, view.match) == (
        [Erg(200)],
        Erg(200),
        Correction(50.0, Level.ERROR),
    )


def test_a_corrected_target_beyond_the_trainers_range_shows_the_watts_the_power_meter_will_read() -> None:
    control = _connected()
    bike = Bike(control, share=0.95)
    control.target(Erg(880), at=0)
    bike.ride(0, 80)
    assert bike.written == [Erg(880), Erg(926), Erg(900)]  # 880 / 0.95, which the trainer clamps to its 900 W
    view = control.view(80)
    assert view.wanted == Erg(855)  # 900 W at the trainer, as the meter reads


def test_another_power_meter_or_trainer_starts_power_match_afresh_keeping_it_on_or_off() -> None:
    control = _connected()
    bike = Bike(control, share=0.97)
    control.target(Erg(200), at=0)
    bike.ride(0, 80)
    control.device_swapped(Source.POWER_METER)
    bike.ride(81, 81)
    assert (bike.written[-1], control.view(81).match) == (Erg(200), Learning())
    control.toggle_power_match()
    control.device_swapped(Source.TRAINER)
    assert control.view(81).match is None
    control.device_swapped(Source.HEART_RATE_STRAP)  # no part in power match


NO_ERG = Capabilities(resistance=ResistanceRange(0, 200, 1), power=None)


def test_r_keeps_the_workout_running_as_guidance_and_e_follows_it_in_erg_again() -> None:
    control = _connected(workout=Workout("W", (Steady(60, Watts(200)),)))
    bike = Bike(control)
    bike.ride(0, 1)
    control.target(Resistance(40), at=1)
    control.nudge_resistance(up=True, at=1)
    bike.ride(2, 2)
    view = control.view(2)
    assert (view.wanted, control.view(2).target_w) == (Resistance(41), 200)
    assert bike.written == [Erg(200), Resistance(41)]
    assert control.erg(at=2) is False  # no watts to ask for
    control.nudge_power(up=True, at=2)
    control.nudge_power(up=True, at=2)
    bike.ride(3, 3)
    assert bike.written[-1] == Erg(204)
    workout = _workout(control, 3)
    assert workout.intensity_percent == 102


def test_in_an_erg_step_the_intensity_moves_by_1_percent_and_there_is_no_resistance_to_change() -> None:
    control = _connected(workout=Workout("W", (Steady(60, Watts(200)),)))
    bike = Bike(control)
    bike.ride(0, 1)
    assert _adjustable(control, 1) == (True, False)
    control.nudge_power(up=True, at=1)
    control.nudge_power(up=True, at=1)
    bike.ride(2, 2)
    assert (bike.written, _workout(control, 2).intensity_percent) == ([Erg(200), Erg(204)], 102)
    control.nudge_resistance(up=True, at=2)
    bike.ride(3, 3)
    assert (bike.written, _workout(control, 3).intensity_percent) == ([Erg(200), Erg(204)], 102)


def test_in_resistance_mode_a_workout_has_both_its_intensity_and_the_resistance_to_change() -> None:
    control = _connected(workout=Workout("W", (Steady(60, Watts(200)),)))
    bike = Bike(control)
    control.target(Resistance(40), at=0)
    bike.ride(0, 1)
    assert _adjustable(control, 1) == (True, True)
    control.nudge_resistance(up=True, at=1)
    bike.ride(2, 2)
    assert (bike.written, _workout(control, 2).intensity_percent) == ([Resistance(40), Resistance(41)], 100)
    control.nudge_power(up=False, at=2)
    bike.ride(3, 3)
    assert bike.written == [Resistance(40), Resistance(41)]  # still in resistance mode
    assert _wanted(control, 3) == Resistance(41)
    assert (control.view(3).target_w, _workout(control, 3).intensity_percent) == (198, 99)


def test_changing_the_intensity_in_resistance_mode_sends_the_trainer_nothing_even_after_it_clamped_the_resistance() -> (
    None
):
    control = _connected(workout=Workout("W", (Steady(60, Watts(200)),)))
    bike = Bike(control)
    control.target(Resistance(150), at=0)
    bike.ride(0, 1)
    control.nudge_power(up=True, at=1)
    assert control.next_write(1) is None
    assert (control.view(1).wanted, control.view(1).target_w) == (Resistance(100), 202)


def test_in_a_free_ride_step_the_resistance_changes_and_the_intensity_does_not() -> None:
    control = _connected(workout=Workout("W", (Steady(2, Watts(200)), FreeRide(10), Steady(60, Watts(300)))))
    bike = Bike(control)
    bike.ride(0, 1)
    assert _adjustable(control, 1) == (True, False)
    assert _adjustable(control, 2.5) == (False, True)  # as soon as the step starts, before the next tick
    bike.ride(2, 5)
    control.nudge_power(up=True, at=5)
    control.nudge_resistance(up=True, at=5)
    bike.ride(6, 11)
    assert bike.written == [Erg(200), Resistance(0), Resistance(1)]
    assert (control.view(11).target_w, _workout(control, 11).intensity_percent) == (None, 100)
    bike.ride(12, 13)
    assert bike.written[3:] == [Erg(300)]
    assert _adjustable(control, 13) == (True, False)


def test_in_a_free_ride_step_e_asks_for_watts_which_left_and_right_change_until_a_step_with_a_target() -> None:
    control = _connected(workout=Workout("W", (Steady(2, Watts(200)), FreeRide(10), Steady(60, Watts(300)))))
    bike = Bike(control)
    bike.ride(0, 3)
    assert control.erg(at=3) is True
    control.target(Erg(150), at=3)
    bike.ride(4, 4)
    control.nudge_power(up=True, at=4)
    bike.ride(5, 11)
    assert bike.written == [Erg(200), Resistance(0), Erg(150), Erg(155)]
    assert (control.view(11).target_w, _adjustable(control, 11)) == (155, (True, False))
    assert _workout(control, 11).intensity_percent == 100
    bike.ride(12, 13)
    assert bike.written[4:] == [Erg(300)]


def test_a_free_ride_step_starts_at_the_resistance_the_rider_last_changed_to() -> None:
    control = _connected(workout=Workout("W", (FreeRide(2), Steady(2, Watts(200)), FreeRide(60))))
    bike = Bike(control)
    control.nudge_resistance(up=True, at=0)
    bike.ride(0, 5)
    assert bike.written == [Resistance(1), Erg(200), Resistance(1)]


def test_a_trainer_without_erg_rides_the_workout_in_resistance_mode_saying_why() -> None:
    control = RideControl(at=0, workout=ScaledWorkout(Workout("W", (Steady(60, Watts(200)),))))
    assert control.trainer_connected(NO_ERG, at=0) == Notice(NO_ERG_WORKOUT, "warning")
    bike = Bike(control, capabilities=NO_ERG)
    bike.ride(0, 1)
    assert control.view(1).wanted == Resistance(0)
    assert control.erg(at=1) == Notice(NO_ERG_WORKOUT, "warning")
    assert _adjustable(control, 1) == (True, True)
    control.nudge_resistance(up=True, at=1)
    control.nudge_power(up=True, at=1)
    bike.ride(2, 2)
    assert bike.written == [Resistance(0), Resistance(1)]
    assert (control.view(2).wanted, control.view(2).target_w) == (Resistance(1), 202)


def test_a_trainer_without_erg_rides_a_workout_that_starts_with_a_free_ride_step_in_resistance_mode() -> None:
    control = RideControl(at=0, workout=ScaledWorkout(Workout("W", (FreeRide(1), Steady(60, Watts(200))))))
    assert control.trainer_connected(NO_ERG, at=0) == Notice(NO_ERG_WORKOUT, "warning")
    bike = Bike(control, capabilities=NO_ERG)
    bike.ride(0, 3)
    assert control.view(3).target_w == 200
    assert all(isinstance(target, Resistance) for target in bike.written)


def test_space_pauses_the_clock_and_the_trainer_keeps_its_target() -> None:
    control = _connected(workout=Workout("W", (Steady(30, Watts(200)), Steady(30, Watts(300)))))
    bike = Bike(control)
    bike.ride(0, 5)
    control.toggle_pause(at=5)
    bike.ride(6, 40)
    view = control.view(40)
    assert (view.elapsed_s, view.stopped, view.pedalling_starts_it) == (5, True, False)
    assert bike.written == [Erg(200)]
    control.toggle_pause(at=40)
    bike.ride(41, 42)
    assert (control.view(42).elapsed_s, control.view(42).stopped) == (7, False)


def test_the_default_ride_counts_down_from_30_minutes_once_the_rider_pedals_and_e_asks_for_watts() -> None:
    control = _connected()
    view, workout = control.view(0), _workout(control, 0)
    assert (workout.name, workout.interval_left_s, view.target_w) == ("Free ride", 1800, None)
    assert (view.elapsed_s, view.stopped, view.pedalling_starts_it) == (0, True, True)
    assert control.erg(at=0) is True
    bike = Bike(control)
    bike.ride(0, 10)
    control.toggle_pause(at=10)
    bike.ride(11, 20)
    view = control.view(20)
    assert (view.elapsed_s, view.stopped, view.pedalling_starts_it) == (10, True, False)
    assert _workout(control, 20).interval_left_s == 1790
    assert bike.written == [Resistance(0)]


def _pedal(control: RideControl, from_s: int, to_s: int, power_w: float | None = 200, cadence_rpm: float = 90) -> None:
    """One sample from the trainer and one tick a second."""
    for at in range(from_s, to_s + 1):
        control.record(Source.TRAINER, Sample(power_w=power_w, cadence_rpm=cadence_rpm), at)
        control.tick(at)


def test_the_power_history_has_the_3_s_mean_for_each_second_of_the_clock() -> None:
    control = _connected()
    for at, watts in enumerate((100, 200, 300, 400)):
        _pedal(control, at, at, watts)
    assert control.view(3).power_history == (100, 150, 200, 300)
    assert control.view(3).mean_power_w == 300


def test_the_power_history_does_not_grow_while_the_clock_is_stopped() -> None:
    control = _connected()
    _pedal(control, 0, 5, 200, cadence_rpm=0)
    assert control.view(5).power_history == ()
    _pedal(control, 6, 10, 200)
    control.toggle_pause(at=10)
    _pedal(control, 11, 20, 300)
    assert control.view(20).power_history == (200,) * 5
    control.toggle_pause(at=20)
    _pedal(control, 21, 22, 300)
    assert control.view(22).power_history == (200,) * 5 + (300,) * 2


def test_the_power_history_has_a_gap_where_no_power_came_in() -> None:
    control = _connected()
    _pedal(control, 0, 2, 200)
    _pedal(control, 3, 6, None)
    _pedal(control, 7, 7, 100)
    assert control.view(7).power_history == (200, 200, 200, 200, 200, None, None, 100)


def test_the_power_history_has_no_hole_when_a_tick_comes_late() -> None:
    control = _connected()
    _pedal(control, 0, 1, 200)
    control.record(Source.TRAINER, Sample(power_w=200, cadence_rpm=90), 3.1)
    control.tick(3.1)
    assert control.view(3.1).power_history == (200,) * 4


def test_the_mean_is_of_the_power_shown_the_power_meters_while_it_is_sending() -> None:
    control = _connected()
    for at in range(3):
        control.record(Source.TRAINER, Sample(power_w=200), at)
        control.record(Source.POWER_METER, Sample(power_w=180), at)
    assert control.view(2).mean_power_w == 180
    for at in range(3, 7):
        control.record(Source.TRAINER, Sample(power_w=200), at)
    assert control.view(6).mean_power_w == 200  # the power meter has gone quiet
    assert control.view(20).mean_power_w is None


def test_in_target_while_the_3_s_mean_is_within_5_percent_of_any_erg_target() -> None:
    control = _connected()
    _pedal(control, 0, 2, 238)
    assert (control.view(2).target_w, control.view(2).in_target) == (None, False)
    control.target(Erg(250), at=2)
    assert (control.view(2).target_w, control.view(2).in_target) == (250, True)  # 4.8% under
    _pedal(control, 3, 3, 180)  # (238 + 238 + 180) / 3 = 219
    assert control.view(3).in_target is False
    _pedal(control, 4, 6, 262)
    assert control.view(6).in_target is True
    control.target(Resistance(40), at=6)
    assert (control.view(6).target_w, control.view(6).in_target) == (None, False)


def test_a_workouts_target_is_what_the_power_is_judged_by_in_resistance_mode_too() -> None:
    control = _connected(workout=Workout("W", (Steady(10, Watts(200)), FreeRide(30))))
    control.target(Resistance(40), at=0)
    _pedal(control, 0, 5, 200)
    assert (control.view(5).target_w, control.view(5).in_target) == (200, True)
    _pedal(control, 6, 12, 200)
    assert (control.view(12).target_w, control.view(12).in_target) == (None, False)


def test_after_a_workout_extensions_are_ridden_at_the_riders_last_resistance() -> None:
    control = _connected(workout=Workout("W", (FreeRide(2), Steady(2, Watts(150)), Steady(2, Watts(250)))))
    bike = Bike(control)
    for _ in range(3):
        control.nudge_resistance(up=True, at=0)
    bike.ride(0, 700)
    assert bike.written == [Resistance(3), Erg(150), Erg(250), Resistance(3)]
    workout, view = _workout(control, 700), control.view(700)
    assert (workout.over, len(workout.steps), view.elapsed_s) == (True, 3, 700)
    assert (view.wanted, view.target_w) == (Resistance(3), None)
    assert len(view.power_history) == 701


def test_an_extension_is_ridden_at_no_resistance_when_the_rider_set_none() -> None:
    control = _connected(workout=Workout("W", (Steady(2, Watts(200)),)))
    bike = Bike(control)
    bike.ride(0, 5)
    assert bike.written == [Erg(200), Resistance(0)]


def test_in_an_extension_the_rider_is_in_manual_control() -> None:
    control = _connected(workout=Workout("W", (Steady(2, Watts(200)),)))
    bike = Bike(control)
    bike.ride(0, 3)
    assert _adjustable(control, 3) == (False, True)
    control.nudge_power(up=True, at=3)
    control.nudge_resistance(up=True, at=3)
    bike.ride(4, 4)
    assert (bike.written[-1], _workout(control, 4).intensity_percent) == (Resistance(1), 100)
    assert control.erg(at=4) is True  # asks for watts
    control.target(Erg(180), at=4)
    assert (_adjustable(control, 4), control.view(4).target_w) == ((True, False), 180)
    control.nudge_power(up=True, at=4)
    bike.ride(5, 700)  # into the third Extension
    assert (bike.written[-1], control.view(700).target_w) == (Erg(185), 185)


def _just_over() -> RideControl:
    """A 10 s workout whose clock has run out at 10 s, before the next tick."""
    control = _connected(workout=Workout("W", (Steady(10, Watts(200)),)))
    Bike(control).ride(0, 9)
    return control


def test_a_workout_is_over_as_soon_as_its_clock_runs_out_without_waiting_for_a_tick() -> None:
    control = _just_over()
    assert (_workout(control, 9.9).interval_left_s, _workout(control, 9.9).over) == (1, False)
    assert (_workout(control, 10).over, control.view(10).wanted) == (True, Resistance(0))
    assert _adjustable(control, 10) == (False, True)


def test_a_target_typed_right_after_the_workout_ends_stays_the_riders_after_the_next_tick() -> None:
    control = _just_over()
    control.target(Erg(150), at=10.5)
    control.tick(11)
    assert (control.view(11).wanted, _workout(control, 11).over) == (Erg(150), True)


def test_keys_right_after_the_workout_ends_are_for_manual_control() -> None:
    control = _just_over()
    assert control.erg(at=10.5) is True
    control.nudge_resistance(up=True, at=10.5)
    assert control.view(10.5).wanted == Resistance(1)


def test_a_resistance_ridden_during_the_workout_carries_on_into_the_extension() -> None:
    control = _just_over()
    control.target(Resistance(40), at=9.5)  # half a second before the end
    assert _adjustable(control, 9.9) == (True, True)
    assert _adjustable(control, 10) == (False, True)
    control.nudge_resistance(up=True, at=10)
    assert control.view(10).wanted == Resistance(41)


ERG_ONLY = Capabilities(resistance=None, power=PowerRange(0, 900))
TWO_STEPS = Workout("W", (Steady(10, Watts(200)), Steady(60, Watts(300))))


def test_during_a_workout_too_the_resistance_moves_by_the_trainers_own_coarser_step() -> None:
    coarse = Capabilities(resistance=ResistanceRange(0, 100, 10), power=PowerRange(0, 900))  # 10% steps
    control = _connected(capabilities=coarse, workout=Workout("W", (FreeRide(60),)))
    for _ in range(3):
        control.nudge_resistance(up=True, at=0)
    assert _settle(control, 0, coarse) == [Resistance(30)]


def _written(control: RideControl, at: float) -> Write:
    """The write the control hands out now, still to be answered."""
    write = control.next_write(at)
    assert write is not None
    return write


def test_during_a_workout_down_goes_on_from_the_resistance_the_trainer_clamped_to() -> None:
    control = _connected(workout=TWO_STEPS)
    _settle(control, 0)
    control.target(Resistance(150), at=0)
    _settle(control, 0)
    assert _wanted(control, 0) == Resistance(100)
    for percent in (99, 98, 97):
        control.nudge_resistance(up=False, at=0)
        assert _settle(control, 0) == [Resistance(percent)]


def test_a_free_ride_step_and_an_extension_start_at_the_resistance_the_trainer_clamped_to() -> None:
    control = _connected(workout=Workout("W", (Steady(2, Watts(200)), FreeRide(2), Steady(2, Watts(250)))))
    bike = Bike(control)
    control.target(Resistance(150), at=0)
    bike.settle(0)
    control.erg(at=0)
    bike.written.clear()
    bike.ride(0, 10)
    assert bike.written == [Erg(200), Resistance(100), Erg(250), Resistance(100)]


def test_a_resistance_clamped_after_e_was_pressed_is_still_the_last_resistance() -> None:
    control = _connected(workout=Workout("W", (Steady(2, Watts(200)), FreeRide(60))))
    bike = Bike(control)
    control.target(Resistance(150), at=0)
    write = _written(control, 0)
    control.erg(at=0)
    control.write_finished(write, Resistance(100))
    bike.ride(0, 5)
    assert bike.written == [Erg(200), Resistance(100)]


def test_a_resistance_set_while_a_clamped_one_was_out_wins_over_the_answer() -> None:
    control = _connected(workout=TWO_STEPS)
    control.target(Resistance(150), at=0)
    write = _written(control, 0)
    control.target(Resistance(40), at=0)
    control.write_finished(write, Resistance(100))
    assert _settle(control, 0) == [Resistance(40)]
    control.nudge_resistance(up=True, at=0)
    assert _settle(control, 0) == [Resistance(41)]


def test_a_refused_resistance_goes_back_to_following_the_workout_in_erg() -> None:
    control = _connected(capabilities=ERG_ONLY, workout=TWO_STEPS)
    bike = Bike(control, capabilities=ERG_ONLY)
    bike.ride(0, 1)
    control.target(Resistance(40), at=1)
    bike.ride(2, 9)
    assert _wanted(control, 9) == Erg(200)
    bike.ride(10, 12)
    assert bike.written == [Erg(200), Resistance(40), Erg(300)]
    assert _wanted(control, 12) == Erg(300)


def test_a_resistance_refused_after_the_step_changed_goes_back_to_the_step_ridden_now() -> None:
    control = _connected(workout=TWO_STEPS)
    bike = Bike(control)
    bike.ride(0, 9)
    control.target(Resistance(40), at=9)
    write = _written(control, 9)
    _pedal(control, 10, 11)
    control.write_finished(write, Rejected("no"))
    assert _settle(control, 11) == [Erg(300)]


def test_a_refused_change_of_resistance_goes_back_to_the_resistance_last_taken_on() -> None:
    control = _connected(workout=TWO_STEPS)
    bike = Bike(control)
    control.target(Resistance(40), at=0)
    bike.ride(0, 1)
    control.nudge_resistance(up=True, at=1)
    assert control.write_finished(_written(control, 1), Rejected("no")) == Notice("no", "error")
    bike.ride(2, 12)  # into the next step
    assert bike.written == [Resistance(40)]
    assert (_wanted(control, 12), control.view(12).target_w) == (Resistance(40), 300)
    control.nudge_resistance(up=True, at=12)
    assert _settle(control, 12) == [Resistance(41)]


def test_a_resistance_refused_by_a_trainer_that_took_nothing_on_yet_follows_the_workout_in_erg() -> None:
    control = RideControl(at=0, workout=ScaledWorkout(TWO_STEPS))
    control.target(Resistance(40), at=0)
    control.trainer_connected(ERG_ONLY, at=0)
    assert _settle(control, 0, ERG_ONLY) == [Resistance(40), Erg(200)]
    assert _wanted(control, 0) == Erg(200)


def test_a_resistance_refused_by_another_trainer_than_the_one_that_took_it_on_follows_the_workout_in_erg() -> None:
    control = _connected(workout=TWO_STEPS)
    control.target(Resistance(40), at=0)
    _settle(control, 0)
    control.trainer_lost()
    control.trainer_connected(ERG_ONLY, at=1)
    assert _settle(control, 1, ERG_ONLY) == [Resistance(40), Erg(200)]


def test_a_refused_resistance_is_forgotten_even_after_e_was_pressed() -> None:
    control = _connected(workout=Workout("W", (FreeRide(2), Steady(2, Watts(200)), FreeRide(60))))
    bike = Bike(control)
    control.target(Resistance(30), at=0)
    bike.settle(0)
    control.target(Resistance(40), at=0)
    write = _written(control, 0)
    control.erg(at=0)
    control.write_finished(write, Rejected("no"))
    bike.ride(0, 5)
    assert bike.written == [Resistance(30), Erg(200), Resistance(30)]


def test_a_newer_resistance_stands_when_the_one_before_it_is_refused() -> None:
    control = _connected(workout=TWO_STEPS)
    _settle(control, 0)
    control.target(Resistance(40), at=0)
    write = _written(control, 0)
    control.nudge_resistance(up=True, at=0)
    control.write_finished(write, Rejected("no"))
    assert _settle(control, 0) == [Resistance(41)]
    assert _wanted(control, 0) == Resistance(41)


def test_a_change_of_intensity_stands_when_the_resistance_before_it_is_refused() -> None:
    control = _connected(workout=TWO_STEPS)
    _settle(control, 0)
    control.target(Resistance(40), at=0)
    write = _written(control, 0)
    control.nudge_power(up=True, at=0)
    control.write_finished(write, Rejected("no"))
    assert _settle(control, 0) == [Erg(202)]


def _refuse(control: RideControl, at: float) -> Mode:
    """The trainer refuses the write out now, whose target this is."""
    write = _written(control, at)
    control.write_finished(write, Rejected("no"))
    return write.target


def test_a_resistance_refused_in_a_free_ride_step_goes_back_to_0_percent_when_none_was_taken_on() -> None:
    control = RideControl(at=0, workout=ScaledWorkout(Workout("W", (FreeRide(20), Steady(60, Watts(200))))))
    control.target(Resistance(60), at=0)
    control.trainer_connected(TRAINER, at=0)
    assert _refuse(control, 0) == Resistance(60)
    assert _settle(control, 0) == [Resistance(0)]
    assert _adjustable(control, 0) == (False, True)


def test_a_resistance_refused_after_a_free_ride_step_began_goes_back_to_the_one_last_taken_on() -> None:
    control = _connected(workout=Workout("W", (Steady(10, Watts(200)), FreeRide(60))))
    control.target(Resistance(30), at=0)
    _settle(control, 0)
    control.erg(at=0)
    Bike(control).ride(0, 9)
    control.target(Resistance(60), at=9)
    write = _written(control, 9)
    _pedal(control, 10, 11)
    control.write_finished(write, Rejected("no"))
    assert _settle(control, 11) == [Resistance(30)]


def test_a_trainer_without_erg_that_refuses_a_resistance_goes_back_to_the_one_last_taken_on() -> None:
    control = _connected(capabilities=NO_ERG, workout=TWO_STEPS)
    control.target(Resistance(30), at=0)
    _settle(control, 0, NO_ERG)
    control.trainer_lost()
    control.target(Resistance(60), at=1)
    control.trainer_connected(NO_ERG, at=1)
    assert _refuse(control, 1) == Resistance(60)
    assert _settle(control, 1, NO_ERG) == [Resistance(30)]


def test_an_e_pressed_before_the_trainer_connected_goes_back_to_resistance_mode_when_refused() -> None:
    control = RideControl(at=0, workout=ScaledWorkout(TWO_STEPS))
    control.target(Resistance(40), at=0)
    control.erg(at=0)
    control.trainer_connected(TRAINER, at=0)
    bike = Bike(control)
    bike.rejected = (Erg,)
    bike.ride(0, 12)  # into the next step
    assert bike.written == [Erg(200), Resistance(40)]


def test_a_refused_e_goes_back_to_resistance_mode_until_e_is_pressed_again() -> None:
    control = _connected(workout=TWO_STEPS)
    bike = Bike(control)
    control.target(Resistance(40), at=0)
    bike.ride(0, 1)
    bike.rejected = (Erg,)
    control.erg(at=1)
    bike.ride(2, 15)  # into the next step
    assert bike.written == [Resistance(40), Erg(200)]
    assert _wanted(control, 15) == Resistance(40)
    bike.rejected = ()
    control.erg(at=15)
    bike.ride(16, 16)
    assert bike.written[2:] == [Erg(300)]


def test_an_e_refused_during_a_ramp_goes_back_to_resistance_mode_though_the_target_has_moved_on() -> None:
    control = _connected(workout=Workout("W", (Ramp(100, Watts(100), Watts(200)),)))
    bike = Bike(control)
    control.target(Resistance(40), at=0)
    bike.ride(0, 1)
    control.erg(at=1)
    write = _written(control, 1)
    _pedal(control, 2, 4)
    control.write_finished(write, Rejected("no"))
    bike.ride(5, 10)
    assert bike.written == [Resistance(40)]
    assert _wanted(control, 10) == Resistance(40)


def test_a_new_steps_refused_target_keeps_the_last_one_and_the_step_after_it_is_tried() -> None:
    steps = (Steady(2, Watts(200)), Steady(2, Watts(250)), Steady(60, Watts(300)))
    control = _connected(workout=Workout("W", steps))
    bike = Bike(control)
    bike.ride(0, 1)
    bike.rejected = (Erg,)
    bike.ride(2, 3)
    assert _wanted(control, 3) == Erg(200)
    bike.rejected = ()
    bike.ride(4, 6)
    assert bike.written == [Erg(200), Erg(250), Erg(300)]


def test_a_trainer_that_refuses_everything_is_not_asked_over_and_over() -> None:
    control = _connected(workout=TWO_STEPS)
    control.target(Resistance(40), at=0)
    _settle(control, 0)
    control.trainer_lost()
    control.trainer_connected(TRAINER, at=1)
    control.erg(at=1)
    assert len(_settle(control, 1, rejected=(Erg, Resistance))) <= 3
    assert _settle(control, 2, rejected=(Erg, Resistance)) == []


def test_a_clamped_erg_target_is_asked_for_once_and_the_next_step_in_full() -> None:
    control = _connected(workout=Workout("W", (Steady(5, Watts(1000)), Steady(60, Watts(950)))))
    bike = Bike(control)
    bike.ride(0, 8)
    # the second write of each pair is the clamped target
    assert bike.written == [Erg(1000), Erg(900), Erg(950), Erg(900)]
    assert _workout(control, 8).intensity_percent == 100


def test_a_free_ride_step_on_a_trainer_that_takes_only_power_targets_holds_the_watts_of_the_step_before() -> None:
    control = _connected(
        capabilities=ERG_ONLY, workout=Workout("W", (Steady(2, Watts(200)), FreeRide(5), Steady(60, Watts(300))))
    )
    bike = Bike(control, capabilities=ERG_ONLY)
    bike.ride(0, 5)
    assert bike.written == [Erg(200)]  # no resistance is sent, which it would refuse
    assert _wanted(control, 5) == Erg(200)
    bike.ride(6, 10)
    assert bike.written[1:] == [Erg(300)]


def test_an_extension_on_a_trainer_that_takes_only_power_targets_holds_the_last_watts_in_manual_control() -> None:
    control = _connected(capabilities=ERG_ONLY, workout=Workout("W", (Steady(2, Watts(200)),)))
    bike = Bike(control, capabilities=ERG_ONLY)
    bike.ride(0, 5)
    assert bike.written == [Erg(200)]
    assert (_wanted(control, 5), _adjustable(control, 5)) == (Erg(200), (True, False))
    control.nudge_power(up=True, at=5)
    bike.ride(6, 6)
    assert bike.written[1:] == [Erg(205)]


def test_the_workout_keeps_running_as_guidance_in_resistance_mode_across_steps() -> None:
    control = _connected(workout=TWO_STEPS)
    bike = Bike(control)
    control.target(Resistance(40), at=0)
    bike.ride(0, 1)
    control.nudge_resistance(up=True, at=1)
    bike.ride(2, 12)
    assert (_wanted(control, 12), control.view(12).target_w) == (Resistance(41), 300)
    control.erg(at=12)
    control.nudge_power(up=True, at=12)
    bike.ride(13, 13)
    assert bike.written == [Resistance(40), Resistance(41), Erg(303)]  # 300 W at 101%


def _pedal_with_a_power_meter(control: RideControl, from_s: int, to_s: int, last_turn_s: int) -> None:
    """A power meter goes on sending its last crank turn after the rider has stopped."""
    for at in range(from_s, to_s + 1):
        still_s = max(0, at - last_turn_s)
        rpm = 90 if still_s <= 3 else 0
        control.record(Source.POWER_METER, Sample(power_w=0, cadence_rpm=rpm, cadence_age_s=still_s), at)
        control.tick(at)


def test_the_clock_stops_3_s_after_the_last_crank_turn_a_power_meter_saw() -> None:
    control = RideControl(0, FREE_RIDE)
    _pedal_with_a_power_meter(control, 0, 20, last_turn_s=10)
    assert (control.view(20).elapsed_s, control.view(20).stopped) == (13, True)


def test_with_a_power_meter_too_a_pause_ends_by_pedalling_after_a_short_stop() -> None:
    control = RideControl(0, FREE_RIDE)
    _pedal_with_a_power_meter(control, 0, 10, last_turn_s=10)
    control.toggle_pause(10)
    _pedal_with_a_power_meter(control, 11, 14, last_turn_s=10)
    assert control.view(14).pedalling_starts_it
    _pedal_with_a_power_meter(control, 15, 20, last_turn_s=20)
    assert (control.view(20).elapsed_s, control.view(20).stopped) == (15, False)


def test_power_match_is_learning_as_soon_as_the_power_meter_sends_and_after_a_swap() -> None:
    control = RideControl(0, FREE_RIDE)
    control.record(Source.POWER_METER, Sample(power_w=200), 0.5)
    assert control.view(0.5).match == Learning()
    control.tick(1)
    control.device_swapped(Source.TRAINER)
    assert control.view(1.5).match == Learning()


def test_the_match_reading_is_gone_while_the_power_meter_is_away() -> None:
    control = RideControl(0, FREE_RIDE)
    control.record(Source.POWER_METER, Sample(power_w=200), 0)
    assert control.view(3).match == Learning()
    assert control.view(4).match is None


# --- from one step to the next

MIXED = Workout("W", (Steady(2, Watts(200)), FreeRide(4), Steady(2, Watts(300)), FreeRide(60)))


def test_a_resistance_typed_in_a_free_ride_step_ends_with_it_and_is_remembered_for_the_next_one() -> None:
    control = _connected(workout=MIXED)
    bike = Bike(control)
    bike.ride(0, 3)
    control.target(Resistance(40), at=3)
    bike.ride(4, 10)
    assert bike.written == [Erg(200), Resistance(0), Resistance(40), Erg(300), Resistance(40)]


def test_watts_typed_in_a_free_ride_step_end_with_it() -> None:
    control = _connected(workout=MIXED)
    bike = Bike(control)
    bike.ride(0, 3)
    control.target(Erg(150), at=3)
    bike.ride(4, 10)
    assert bike.written == [Erg(200), Resistance(0), Erg(150), Erg(300), Resistance(0)]


@pytest.mark.parametrize(
    ("typed", "written"),
    [(Erg(150), [Resistance(30), Erg(150), Resistance(30)]), (Resistance(50), [Resistance(30), Resistance(50)])],
)
def test_after_a_free_ride_step_a_workout_ridden_in_resistance_mode_is_ridden_so_again(
    typed: Erg | Resistance, written: list[Mode]
) -> None:
    control = _connected(workout=MIXED)
    bike = Bike(control)
    control.target(Resistance(30), at=0)
    bike.ride(0, 3)
    control.target(typed, at=3)
    bike.ride(4, 7)
    assert bike.written == written
    assert (_wanted(control, 7), control.view(7).target_w) == (written[-1], 300)


@pytest.mark.parametrize("typed", [Erg(150), Resistance(40)])
def test_what_the_rider_chose_carries_on_from_free_ride_step_to_free_ride_step_to_extension(
    typed: Erg | Resistance,
) -> None:
    control = _connected(workout=Workout("W", (FreeRide(5), FreeRide(5))))
    bike = Bike(control)
    control.target(typed, at=0)
    bike.ride(0, 700)
    assert bike.written == [typed]
    assert _wanted(control, 700) == typed


def test_in_the_default_ride_the_riders_watts_are_sent_once_and_hold_into_the_second_extension() -> None:
    control = _connected()
    bike = Bike(control)
    bike.ride(0, 5)
    control.target(Erg(180), at=5)
    bike.ride(6, 2150)
    assert bike.written == [Resistance(0), Erg(180)]
    assert (_workout(control, 1801).interval_left_s, _workout(control, 2150).over) == (299, True)
    assert control.view(2150).target_w == 180


def test_watts_confirmed_only_once_a_step_with_a_target_has_begun_do_not_replace_its_target() -> None:
    control = _connected(workout=MIXED)
    bike = Bike(control)
    bike.ride(0, 5)
    assert control.erg(at=5) is True
    bike.ride(6, 6)
    control.target(Erg(150), at=6)
    bike.ride(7, 7)
    assert bike.written == [Erg(200), Resistance(0), Erg(300)]


def test_a_reconnected_trainer_gets_the_riders_own_watts_back_in_a_free_ride_step() -> None:
    control = _connected(workout=Workout("W", (Steady(2, Watts(200)), FreeRide(60))))
    bike = Bike(control)
    bike.ride(0, 3)
    control.target(Erg(150), at=3)
    bike.ride(4, 4)
    control.trainer_lost()
    control.trainer_connected(TRAINER, at=5)
    assert _settle(control, 5) == [Erg(150)]


# --- refused in a step without a target


def test_watts_refused_in_a_free_ride_step_go_back_to_what_the_trainer_last_took_on() -> None:
    control = _connected(workout=MIXED)
    bike = Bike(control)
    bike.ride(0, 3)
    bike.rejected = (Erg,)
    control.target(Erg(150), at=3)
    bike.ride(4, 5)
    assert _wanted(control, 5) == Resistance(0)
    bike.rejected = ()
    bike.ride(6, 6)
    assert bike.written == [Erg(200), Resistance(0), Erg(150), Erg(300)]


def test_a_resistance_refused_in_a_free_ride_step_goes_back_to_the_riders_watts_and_is_forgotten() -> None:
    control = _connected(workout=MIXED)
    bike = Bike(control)
    bike.ride(0, 3)
    control.target(Erg(150), at=3)
    bike.settle(3)
    bike.rejected = (Resistance,)
    control.target(Resistance(60), at=3)
    bike.ride(4, 5)
    assert _wanted(control, 5) == Erg(150)
    bike.rejected = ()
    bike.ride(6, 8)
    assert bike.written == [Erg(200), Resistance(0), Erg(150), Resistance(60), Erg(300), Resistance(0)]


def test_watts_refused_before_the_trainer_took_anything_on_go_back_to_the_last_resistance() -> None:
    control = RideControl(at=0, workout=FREE_RIDE)
    control.target(Erg(150), at=0)
    control.trainer_connected(TRAINER, at=0)
    assert _settle(control, 0, rejected=(Erg,)) == [Erg(150), Resistance(0)]


def test_the_riders_own_watts_refused_say_nothing_of_how_the_workout_is_ridden() -> None:
    control = _connected(workout=MIXED)
    bike = Bike(control)
    control.target(Resistance(30), at=0)
    bike.settle(0)
    control.trainer_lost()
    control.erg(at=1)  # not asked of a trainer before the free-ride step begins
    _pedal(control, 1, 4)
    control.target(Erg(150), at=4)
    control.trainer_connected(TRAINER, at=4)
    assert _refuse(control, 4) == Erg(150)
    bike.written.clear()
    bike.ride(5, 8)
    assert bike.written == [Resistance(30), Erg(300)]


def test_a_resistance_typed_in_a_free_ride_step_and_refused_in_the_next_step_leaves_it_followed_in_erg() -> None:
    control = _connected(workout=MIXED)
    bike = Bike(control)
    bike.ride(0, 5)
    control.target(Resistance(60), at=5)
    write = _written(control, 5)
    _pedal(control, 6, 6)
    control.write_finished(write, Rejected("no"))
    bike.written.clear()
    bike.ride(7, 9)
    assert bike.written == [Erg(300), Resistance(0)]


def _r_sent_only_once_a_free_ride_step_has_begun() -> tuple[RideControl, Bike]:
    """The rider asked for 40% in the step before, while the trainer was away."""
    control = _connected(workout=MIXED)
    bike = Bike(control)
    bike.ride(0, 1)
    control.trainer_lost()
    control.target(Resistance(40), at=1)
    _pedal(control, 2, 3)
    control.trainer_connected(TRAINER, at=3)
    bike.written.clear()
    return control, bike


def test_an_r_sent_only_once_a_free_ride_step_has_begun_and_refused_goes_back_to_following_in_erg() -> None:
    control, bike = _r_sent_only_once_a_free_ride_step_has_begun()
    assert _refuse(control, 3) == Resistance(40)
    bike.ride(4, 7)
    assert bike.written == [Resistance(0), Erg(300)]


def test_an_r_taken_on_in_a_free_ride_step_stands_when_a_later_resistance_is_refused_there() -> None:
    control, bike = _r_sent_only_once_a_free_ride_step_has_begun()
    bike.settle(3)
    control.target(Resistance(60), at=3)
    assert _refuse(control, 3) == Resistance(60)
    bike.ride(4, 7)
    assert bike.written == [Resistance(40)]
    assert (_wanted(control, 7), control.view(7).target_w) == (Resistance(40), 300)


def test_a_trainer_that_refuses_a_workouts_resistance_after_the_riders_own_watts_follows_it_in_erg() -> None:
    control = _connected(workout=MIXED)
    bike = Bike(control)
    control.target(Resistance(30), at=0)
    bike.ride(0, 3)
    control.target(Erg(150), at=3)
    bike.ride(4, 5)
    bike.rejected = (Resistance,)
    bike.ride(6, 7)
    assert bike.written == [Resistance(30), Erg(150), Resistance(30), Erg(300)]


# --- a trainer that takes only one kind of target, without one from the workout


def test_a_trainer_that_takes_only_power_targets_has_no_target_in_the_default_ride_until_watts_are_typed() -> None:
    control = _connected(capabilities=ERG_ONLY)
    bike = Bike(control, capabilities=ERG_ONLY)
    bike.ride(0, 3)
    assert (bike.written, _wanted(control, 3), _adjustable(control, 3)) == ([], Free(), (False, False))
    control.target(Erg(150), at=3)
    bike.ride(4, 2000)
    assert bike.written == [Erg(150)]


def test_a_resistance_the_rider_types_is_still_sent_to_a_trainer_that_takes_only_power_targets() -> None:
    control = RideControl(at=0, workout=FREE_RIDE)
    control.target(Resistance(40), at=0)
    control.trainer_connected(ERG_ONLY, at=0)
    write = _written(control, 0)
    assert write.target == Resistance(40)
    assert control.write_finished(write, Rejected("no")) == Notice("no", "error")
    assert (_settle(control, 0, ERG_ONLY), _wanted(control, 0)) == ([], Free())


def test_a_refused_resistance_leaves_a_trainer_that_takes_only_power_targets_at_its_watts() -> None:
    control = _connected(capabilities=ERG_ONLY, workout=MIXED)
    bike = Bike(control, capabilities=ERG_ONLY)
    bike.ride(0, 3)
    control.target(Resistance(40), at=3)
    bike.ride(4, 9)
    assert bike.written == [Erg(200), Resistance(40), Erg(300)]


def test_a_resistance_refused_only_once_a_free_ride_step_has_begun_leaves_the_trainer_at_its_watts() -> None:
    control = _connected(capabilities=ERG_ONLY, workout=MIXED)
    bike = Bike(control, capabilities=ERG_ONLY)
    bike.ride(0, 1)
    control.target(Resistance(40), at=1)
    write = _written(control, 1)
    _pedal(control, 2, 2)
    control.write_finished(write, Rejected("no"))
    bike.ride(3, 7)
    assert bike.written == [Erg(200), Erg(300)]


def test_a_trainer_that_takes_only_power_targets_gets_the_watts_it_held_back_on_reconnecting() -> None:
    control = _connected(capabilities=ERG_ONLY, workout=Workout("W", (Steady(2, Watts(200)), FreeRide(60))))
    bike = Bike(control, capabilities=ERG_ONLY)
    bike.ride(0, 1)
    control.trainer_lost()
    _pedal(control, 2, 4)
    control.trainer_connected(ERG_ONLY, at=4)
    assert _settle(control, 4, ERG_ONLY) == [Erg(200)]


def test_a_trainer_swapped_in_a_free_ride_step_is_not_sent_a_resistance_it_cannot_take_and_the_next_one_is() -> None:
    control = _connected()
    assert _settle(control, 0) == [Resistance(0)]
    control.trainer_lost()
    control.trainer_connected(ERG_ONLY, at=1)
    assert (_settle(control, 1, ERG_ONLY), _wanted(control, 1)) == ([], Free())
    control.trainer_lost()
    control.trainer_connected(TRAINER, at=2)
    assert _settle(control, 2) == [Resistance(0)]


def test_watts_held_from_a_step_that_is_over_are_not_sent_to_a_new_trainer_that_takes_a_resistance() -> None:
    control = _connected(capabilities=ERG_ONLY, workout=Workout("W", (Steady(2, Watts(200)), FreeRide(60))))
    Bike(control, capabilities=ERG_ONLY).ride(0, 3)
    control.trainer_lost()
    control.trainer_connected(TRAINER, at=4)
    assert _settle(control, 4) == [Resistance(0)]


def test_watts_held_and_then_refused_do_not_make_a_resistance_go_to_a_trainer_that_takes_none() -> None:
    control = _connected(capabilities=ERG_ONLY, workout=Workout("W", (Steady(2, Watts(200)), FreeRide(60))))
    write = _written(control, 0)
    _pedal(control, 0, 3)
    control.write_finished(write, Rejected("no"))
    assert (_settle(control, 3, ERG_ONLY), _wanted(control, 3)) == ([], Free())


def test_a_trainer_without_erg_rides_the_default_ride_without_a_notice_until_e_is_pressed() -> None:
    control = RideControl(at=0, workout=FREE_RIDE)
    assert control.trainer_connected(NO_ERG, at=0) is None
    bike = Bike(control, capabilities=NO_ERG)
    bike.ride(0, 1)
    assert control.erg(at=1) == Notice(NO_ERG_WORKOUT, "warning")
    bike.ride(2, 1900)
    assert control.erg(at=1900) == Notice(NO_ERG_WORKOUT, "warning")  # in an Extension
    assert bike.written == [Resistance(0)]


def test_a_trainer_without_erg_keeps_the_resistance_from_a_free_ride_step_in_the_steps_after_it() -> None:
    control = _connected(capabilities=NO_ERG, workout=MIXED)
    bike = Bike(control, capabilities=NO_ERG)
    bike.ride(0, 3)
    control.nudge_resistance(up=True, at=3)
    bike.ride(4, 12)
    assert bike.written == [Resistance(0), Resistance(1)]
