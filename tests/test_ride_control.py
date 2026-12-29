from collections.abc import Collection

from trainer_app import ftms
from trainer_app.modes import Erg, Free, Mode, Resistance
from trainer_app.power_match import Correction, Learning, Level
from trainer_app.readings import Sample, Source
from trainer_app.ride_control import NO_ERG_WORKOUT, Notice, RideControl
from trainer_app.trainer import Capabilities, Rejected
from trainer_app.workout import FreeRide, Steady, Watts, Workout
from trainer_app.workout_ride import WorkoutView

TRAINER = Capabilities(resistance=ftms.ResistanceRange(0, 200, 1), power=ftms.PowerRange(0, 900))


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


PENDING, TAKEN_ON = True, False


def _wanted(control: RideControl, at: float) -> tuple[Mode, bool]:
    view = control.view(at)
    return view.wanted, view.pending


def _workout(control: RideControl, at: float) -> WorkoutView:
    workout = control.view(at).workout
    assert workout is not None
    return workout


def test_a_typed_target_goes_to_the_trainer_once_connected_and_shows_once_the_trainer_has_taken_it() -> None:
    control = RideControl(at=0)
    control.target(Erg(200), at=0)
    assert control.next_write(0) is None  # no trainer yet
    assert _wanted(control, 0) == (Erg(200), PENDING)
    control.trainer_connected(TRAINER, at=0)
    assert _settle(control, 0) == [Erg(200)]
    assert _wanted(control, 0) == (Erg(200), TAKEN_ON)


def _connected(at: float = 0, capabilities: Capabilities = TRAINER, workout: Workout | None = None) -> RideControl:
    control = RideControl(at=at, workout=workout)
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
    assert _wanted(control, 0) == (Erg(210), TAKEN_ON)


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
    assert _wanted(control, 0) == (Erg(195), TAKEN_ON)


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
    assert _wanted(control, 0) == (Resistance(49), TAKEN_ON)


def test_the_resistance_moves_by_the_trainers_own_step_when_that_is_more_than_1_percent() -> None:
    coarse = Capabilities(resistance=ftms.ResistanceRange(0, 200, 5), power=ftms.PowerRange(0, 900))  # 2.5% steps
    control = _connected(capabilities=coarse)
    control.target(Resistance(50), at=0)
    control.nudge_resistance(up=True, at=0)
    assert _settle(control, 0, coarse) == [Resistance(52.5)]


def test_a_target_beyond_the_trainers_range_shows_as_the_trainer_clamped_it() -> None:
    control = _connected()
    control.target(Erg(9999), at=0)
    _settle(control, 0)
    assert _wanted(control, 0) == (Erg(900), TAKEN_ON)


def test_a_rejected_target_falls_back_to_the_last_accepted_one_saying_why() -> None:
    control = _connected()
    control.target(Erg(150), at=0)
    _settle(control, 0)
    control.target(Resistance(40), at=0)
    write = control.next_write(0)
    assert write is not None
    notice = control.write_finished(write, Rejected("Trainer rejected resistance 40%: FAILED"))
    assert notice == Notice("Trainer rejected resistance 40%: FAILED", "error")
    assert _wanted(control, 0) == (Erg(150), TAKEN_ON)
    assert _settle(control, 0) == []


def test_until_a_mode_is_picked_there_is_no_power_or_resistance_to_change() -> None:
    control = _connected()
    assert _adjustable(control, 0) == (False, False)
    control.nudge_power(up=True, at=0)
    control.nudge_resistance(up=True, at=0)
    assert _settle(control, 0) == []
    assert _wanted(control, 0) == (Free(), TAKEN_ON)


def test_a_reconnected_trainer_is_sent_the_target_again() -> None:
    control = _connected()
    control.target(Erg(200), at=0)
    _settle(control, 0)
    control.trainer_lost()
    assert control.next_write(1) is None
    control.trainer_connected(TRAINER, at=2)
    assert _settle(control, 2) == [Erg(200)]
    assert _wanted(control, 2) == (Erg(200), TAKEN_ON)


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
    assert _wanted(control, 1) == (Erg(200), TAKEN_ON)


def test_the_power_meter_gives_power_and_cadence_with_the_trainers_power_beside_it_until_it_goes_quiet() -> None:
    control = _connected()
    control.record(Source.TRAINER, Sample(power_w=200, cadence_rpm=80, speed_kmh=30, heart_rate_bpm=120), at=0)
    view = control.view(0)
    assert (view.shown, view.show_trainer_power) == (Sample(200, 80, 30, 120), False)
    control.record(Source.POWER_METER, Sample(power_w=231, cadence_rpm=70), at=0)
    view = control.view(1)
    assert (view.shown, view.trainer_power_w, view.show_trainer_power) == (Sample(231, 70, 30, 120), 200, True)
    control.record(Source.TRAINER, Sample(power_w=205, cadence_rpm=81, speed_kmh=30), at=3.5)
    view = control.view(4)  # the power meter is stale 3 s after its last sample
    assert (view.shown, view.show_trainer_power) == (Sample(205, 81, 30, None), False)


def test_the_power_graph_has_a_point_for_each_sample_of_the_power_shown() -> None:
    control = _connected()
    assert control.view(0).power_graph == (0.0,) * 240
    control.record(Source.TRAINER, Sample(power_w=200), at=0)
    control.record(Source.POWER_METER, Sample(power_w=231), at=0.5)
    control.record(Source.TRAINER, Sample(power_w=205), at=1)  # not shown: the power meter's is
    control.record(Source.POWER_METER, Sample(power_w=245), at=1.5)
    graph = control.view(1.5).power_graph
    assert (len(graph), graph[-3:]) == (240, (200, 231, 245))


class Bike:
    """A trainer that holds the last ERG target it took on, and a power meter that reads `share` of its power."""

    def __init__(self, control: RideControl, share: float | None = None, capabilities: Capabilities = TRAINER) -> None:
        self.control = control
        self.share = share
        self.capabilities = capabilities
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
        for target in _settle(self.control, at, self.capabilities):
            self.written.append(target)
            applied = _applied(target, self.capabilities, ())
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
    assert (view.wanted, view.matched, view.match) == (Erg(200), True, Correction(-3.0, Level.OK))


def test_m_switches_power_match_off_and_on() -> None:
    control = _connected()
    bike = Bike(control, share=0.97)
    control.target(Erg(200), at=0)
    bike.ride(0, 80)
    control.toggle_power_match()
    bike.ride(81, 81)
    view = control.view(81)
    assert (bike.written[-1], view.wanted, view.matched, view.match) == (Erg(200), Erg(200), False, None)
    control.toggle_power_match()
    bike.ride(82, 82)
    view = control.view(82)
    assert (bike.written[-1], view.wanted, view.matched) == (Erg(206), Erg(200), True)


def test_a_power_meter_far_off_the_trainer_shows_an_error_and_is_not_followed() -> None:
    control = _connected()
    bike = Bike(control, share=1.5)
    control.target(Erg(200), at=0)
    bike.ride(0, 80)
    view = control.view(80)
    assert (bike.written, view.wanted, view.matched, view.match) == (
        [Erg(200)],
        Erg(200),
        False,
        Correction(50.0, Level.ERROR),
    )


def test_a_corrected_target_beyond_the_trainers_range_shows_the_watts_the_power_meter_will_read() -> None:
    control = _connected()
    bike = Bike(control, share=0.95)
    control.target(Erg(880), at=0)
    bike.ride(0, 80)
    assert bike.written == [Erg(880), Erg(926), Erg(900)]  # 880 / 0.95, which the trainer clamps to its 900 W
    view = control.view(80)
    assert (view.wanted, view.matched) == (Erg(855), True)  # 900 W at the trainer, as the meter reads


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


NO_ERG = Capabilities(resistance=ftms.ResistanceRange(0, 200, 1), power=None)


def test_a_workout_steps_the_trainer_through_its_targets_then_hands_back_control() -> None:
    control = _connected(workout=Workout("W", (Steady(1, Watts(150)), Steady(1, Watts(250)))))
    bike = Bike(control)
    bike.ride(0, 1)
    assert control.view(1).wanted == Erg(250)
    bike.ride(2, 3)
    assert bike.written == [Erg(150), Erg(250)]
    view = control.view(3)
    assert (view.workout_done, view.workout, view.wanted) == (True, None, Erg(250))
    control.target(Erg(180), at=3)
    assert _wanted(control, 3) == (Erg(180), PENDING)
    assert control.view(3).workout_done is False


def test_without_a_workout_there_is_no_workout_to_show_and_e_asks_for_watts() -> None:
    control = _connected()
    assert (control.view(0).workout, control.view(0).workout_done) == (None, False)
    assert control.erg(at=0) is True


def test_space_pauses_the_workout_clock_and_the_trainer_keeps_its_target() -> None:
    control = _connected(workout=Workout("W", (Steady(30, Watts(200)), Steady(30, Watts(300)))))
    bike = Bike(control)
    bike.ride(0, 5)
    control.toggle_pause(at=5)
    bike.ride(6, 40)
    workout = _workout(control, 40)
    assert (workout.elapsed_s, workout.paused, bike.written) == (5, True, [Erg(200)])
    control.toggle_pause(at=40)
    bike.ride(41, 42)
    workout = _workout(control, 42)
    assert (workout.elapsed_s, workout.paused) == (7, False)


def test_r_keeps_the_workout_running_as_guidance_and_e_follows_it_in_erg_again() -> None:
    control = _connected(workout=Workout("W", (Steady(60, Watts(200)),)))
    bike = Bike(control)
    bike.ride(0, 1)
    control.target(Resistance(40), at=1)
    control.nudge_resistance(up=True, at=1)
    bike.ride(2, 2)
    view = control.view(2)
    assert (view.wanted, _workout(control, 2).target_w) == (Resistance(41), 200)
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
    assert _wanted(control, 3) == (Resistance(41), TAKEN_ON)
    assert (_workout(control, 3).target_w, _workout(control, 3).intensity_percent) == (198, 99)


def test_changing_the_intensity_in_resistance_mode_sends_the_trainer_nothing_even_after_it_clamped_the_resistance() -> (
    None
):
    control = _connected(workout=Workout("W", (Steady(60, Watts(200)),)))
    bike = Bike(control)
    control.target(Resistance(150), at=0)
    bike.ride(0, 1)
    control.nudge_power(up=True, at=1)
    assert control.next_write(1) is None
    assert (control.view(1).wanted, _workout(control, 1).target_w) == (Resistance(100), 202)


def test_in_a_free_ride_step_the_intensity_is_for_the_steps_to_come_and_the_resistance_changes_now() -> None:
    control = _connected(workout=Workout("W", (Steady(2, Watts(200)), FreeRide(10), Steady(60, Watts(300)))))
    bike = Bike(control)
    bike.ride(0, 1)
    assert _adjustable(control, 1) == (True, False)
    assert _adjustable(control, 2.5) == (True, True)  # as soon as the step starts, before the next tick
    bike.ride(2, 5)
    control.nudge_power(up=True, at=5)
    control.nudge_resistance(up=True, at=5)
    bike.ride(6, 11)
    assert bike.written == [Erg(200), Resistance(0), Resistance(1)]
    bike.ride(12, 13)
    assert bike.written[3:] == [Erg(303)]
    assert _adjustable(control, 13) == (True, False)


def test_a_free_ride_step_starts_at_the_resistance_the_rider_last_changed_to() -> None:
    control = _connected(workout=Workout("W", (FreeRide(2), Steady(2, Watts(200)), FreeRide(60))))
    bike = Bike(control)
    control.nudge_resistance(up=True, at=0)
    bike.ride(0, 5)
    assert bike.written == [Resistance(1), Erg(200), Resistance(1)]


def test_once_the_workout_is_over_the_last_target_is_what_can_be_changed() -> None:
    control = _connected(workout=Workout("W", (Steady(2, Watts(200)),)))
    bike = Bike(control)
    bike.ride(0, 1)
    assert _adjustable(control, 2.5) == (True, False)  # over, but not ticked yet
    bike.ride(2, 3)
    assert _adjustable(control, 3) == (True, False)
    control.nudge_resistance(up=True, at=3)
    assert (control.view(3).wanted, control.view(3).workout_done) == (Erg(200), True)
    control.nudge_power(up=True, at=3)
    assert _settle(control, 3) == [Erg(205)]
    assert (control.view(3).wanted, control.view(3).workout_done) == (Erg(205), False)


def test_target_w_and_in_target_follow_the_step_and_a_free_ride_step_has_neither() -> None:
    control = _connected(workout=Workout("W", (Steady(10, Watts(200)), FreeRide(30))))
    bike = Bike(control)
    bike.ride(0, 0)  # the trainer has yet to get to 200 W
    workout = _workout(control, 0)
    assert (workout.target_w, workout.in_target) == (200, False)
    bike.ride(1, 4)
    workout = _workout(control, 4)
    assert (workout.target_w, workout.in_target) == (200, True)
    bike.ride(5, 12)
    workout = _workout(control, 12)
    assert (workout.target_w, workout.in_target) == (None, False)


def test_a_trainer_without_erg_rides_the_workout_in_resistance_mode_saying_why() -> None:
    control = RideControl(at=0, workout=Workout("W", (Steady(60, Watts(200)),)))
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
    assert (control.view(2).wanted, _workout(control, 2).target_w) == (Resistance(1), 202)


def test_a_trainer_without_erg_rides_a_workout_that_starts_with_a_free_ride_step_in_resistance_mode() -> None:
    control = RideControl(at=0, workout=Workout("W", (FreeRide(1), Steady(60, Watts(200)))))
    assert control.trainer_connected(NO_ERG, at=0) == Notice(NO_ERG_WORKOUT, "warning")
    bike = Bike(control, capabilities=NO_ERG)
    bike.ride(0, 3)
    assert _workout(control, 3).target_w == 200
    assert all(isinstance(target, Resistance) for target in bike.written)


def test_during_a_workout_a_target_the_trainer_has_yet_to_take_on_is_pending_too() -> None:
    control = _connected(workout=Workout("W", (Steady(60, Watts(200)),)))
    assert _wanted(control, 0) == (Erg(200), PENDING)
    _settle(control, 0)
    assert _wanted(control, 0) == (Erg(200), TAKEN_ON)


def _just_over() -> RideControl:
    """A 10 s workout whose clock has run out at 10 s, before the next tick."""
    control = _connected(workout=Workout("W", (Steady(10, Watts(200)),)))
    Bike(control).ride(0, 9)
    return control


def test_a_workout_is_done_as_soon_as_its_clock_runs_out_without_waiting_for_a_tick() -> None:
    control = _just_over()
    assert (_workout(control, 9.9).interval_left_s, control.view(9.9).workout_done) == (1, False)
    view = control.view(10)
    assert (view.workout, view.workout_done, view.wanted) == (None, True, Erg(200))


def test_a_target_typed_right_after_the_workout_ends_stays_the_riders_after_the_next_tick() -> None:
    control = _just_over()
    control.target(Resistance(40), at=10.5)
    assert (control.view(10.5).wanted, control.view(10.5).workout_done) == (Resistance(40), False)
    control.tick(11)
    assert (control.view(11).wanted, control.view(11).workout_done) == (Resistance(40), False)


def test_keys_right_after_the_workout_ends_work_as_without_a_workout() -> None:
    control = _just_over()
    assert control.erg(at=10.5) is True
    control.nudge_power(up=True, at=10.5)
    assert (control.view(10.5).wanted, control.view(10.5).workout_done) == (Erg(205), False)


def test_right_after_a_workout_ridden_in_resistance_mode_ends_only_the_resistance_can_be_changed() -> None:
    control = _just_over()
    control.target(Resistance(40), at=9.5)  # half a second before the end
    assert _adjustable(control, 9.9) == (True, True)
    assert _adjustable(control, 10) == (False, True)
    control.nudge_resistance(up=True, at=10)
    assert (control.view(10).wanted, control.view(10).workout_done) == (Resistance(41), False)


def test_a_target_is_not_matched_while_the_trainer_is_away() -> None:
    control = _connected()
    bike = Bike(control, share=0.97)
    control.target(Erg(200), at=0)
    bike.ride(0, 80)
    assert control.view(80).matched is True
    control.trainer_lost()
    view = control.view(80)
    assert (view.wanted, view.pending, view.matched) == (Erg(200), True, False)
    control.trainer_connected(TRAINER, at=81)
    assert control.view(81).matched is True
