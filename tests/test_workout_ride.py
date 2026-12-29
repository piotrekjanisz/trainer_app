import pytest

from trainer_app.modes import Erg, Resistance
from trainer_app.power_zone import Zone
from trainer_app.readings import Sample
from trainer_app.workout import FreeRide, Ramp, Repeat, Steady, Watts, Workout
from trainer_app.workout_ride import StepView, WorkoutRide, WorkoutView

PEDALLING = Sample(power_w=200, cadence_rpm=90)
STOPPED = Sample(power_w=0, cadence_rpm=0)


def _ride(ride: WorkoutRide, from_s: int, to_s: int, sample: Sample = PEDALLING) -> None:
    """Records the power and cadence shown once a second, as the app does."""
    for at in range(from_s, to_s + 1):
        ride.record(at, sample)


def _view(ride: WorkoutRide, at: float) -> WorkoutView:
    view = ride.view(at)
    assert view is not None
    return view


def test_the_first_target_is_wanted_before_the_first_pedal_stroke_and_the_clock_waits_for_it() -> None:
    ride = WorkoutRide(Workout("W", (Steady(60, Watts(200)), Steady(60, Watts(300)))))
    _ride(ride, 0, 10, STOPPED)
    assert (ride.wanted(10), ride.elapsed_s(10)) == (Erg(200), 0)
    _ride(ride, 11, 80)
    assert (ride.wanted(80), ride.elapsed_s(80)) == (Erg(300), 69)


def test_the_clock_pauses_3_s_after_the_cadence_drops_under_20_rpm_and_resumes_on_pedalling() -> None:
    ride = WorkoutRide(Workout("W", (Steady(600, Watts(200)),)))
    _ride(ride, 0, 30)
    _ride(ride, 31, 40, Sample(power_w=50, cadence_rpm=19))
    _ride(ride, 41, 60, Sample())  # the trainer reports no cadence at all
    assert (ride.elapsed_s(60), ride.paused(60)) == (33, True)
    assert ride.wanted(60) == Erg(200)  # the trainer keeps the step's target
    _ride(ride, 61, 70)
    assert (ride.elapsed_s(70), ride.paused(70)) == (42, False)


def test_space_pauses_the_clock_while_pedalling_until_it_is_pressed_again() -> None:
    ride = WorkoutRide(Workout("W", (Steady(600, Watts(200)),)))
    _ride(ride, 0, 10)
    ride.toggle_pause(10.5)
    _ride(ride, 11, 30)
    assert (ride.elapsed_s(30), ride.paused(30)) == (10.5, True)
    ride.toggle_pause(30.5)
    _ride(ride, 31, 40)
    assert (ride.elapsed_s(40), ride.paused(40)) == (20, False)


def test_space_resumes_a_clock_that_paused_by_itself_and_it_pauses_again_3_s_later_without_pedalling() -> None:
    ride = WorkoutRide(Workout("W", (Steady(600, Watts(200)),)))
    _ride(ride, 0, 10)
    ride.toggle_pause(20)  # nothing recorded since 10 s: paused by itself at 13 s
    assert (ride.elapsed_s(22), ride.paused(22)) == (15, False)
    _ride(ride, 23, 30, STOPPED)
    assert (ride.elapsed_s(30), ride.paused(30)) == (16, True)


def test_the_intensity_changes_by_1_percent_between_50_and_150_percent() -> None:
    ride = WorkoutRide(Workout("W", (Steady(600, Watts(250)),)))
    for _ in range(5):
        ride.nudge_intensity(up=True)
    assert (ride.intensity_percent, ride.wanted(0)) == (105, Erg(262))
    for _ in range(100):
        ride.nudge_intensity(up=False)
    assert (ride.intensity_percent, ride.wanted(0)) == (50, Erg(125))
    for _ in range(200):
        ride.nudge_intensity(up=True)
    assert (ride.intensity_percent, ride.wanted(0)) == (150, Erg(375))


def test_a_free_ride_step_wants_the_last_resistance_the_rider_set_and_erg_after_it() -> None:
    ride = WorkoutRide(Workout("W", (FreeRide(60), Steady(60, Watts(200)), FreeRide(60))))
    _ride(ride, 0, 10)
    assert ride.wanted(10) == Resistance(0)
    for _ in range(3):
        ride.nudge_resistance(up=True, trainer_step_percent=10)  # moves by the trainer's coarser step
    _ride(ride, 11, 70)
    assert (ride.wanted(70), ride.intensity_percent) == (Erg(200), 100)
    _ride(ride, 71, 130)
    assert ride.wanted(130) == Resistance(30)


def test_in_resistance_mode_the_workout_keeps_running_as_guidance_until_the_rider_follows_it_in_erg_again() -> None:
    ride = WorkoutRide(Workout("W", (Steady(60, Watts(200)), FreeRide(60), Steady(60, Watts(300)))))
    ride.ride_resistance(40)
    _ride(ride, 0, 130)
    ride.nudge_resistance(up=True)
    assert (ride.wanted(130), _view(ride, 130).target_w, ride.follows_erg) == (Resistance(41), 300, False)
    ride.follow_in_erg()
    ride.nudge_intensity(up=True)
    assert (ride.wanted(130), ride.follows_erg) == (Erg(303), True)  # 300 W at 101%


def test_in_target_while_the_3_s_average_of_the_power_shown_is_within_5_percent_of_the_target() -> None:
    ride = WorkoutRide(Workout("W", (Steady(60, Watts(250)), FreeRide(60))))
    _ride(ride, 0, 10, Sample(power_w=238, cadence_rpm=90))  # 4.8% under
    assert _view(ride, 10).in_target is True
    _ride(ride, 11, 11, Sample(power_w=180, cadence_rpm=90))  # (238 + 238 + 180) / 3 = 219
    assert _view(ride, 11).in_target is False
    _ride(ride, 12, 13, Sample(power_w=262, cadence_rpm=90))  # (180 + 262 + 262) / 3 = 235
    assert _view(ride, 13).in_target is False
    _ride(ride, 14, 14, Sample(power_w=262, cadence_rpm=90))
    assert _view(ride, 14).in_target is True
    _ride(ride, 15, 70)
    assert _view(ride, 70).in_target is False  # no target to be in


THRESHOLD = Workout(
    "Threshold",
    (
        Ramp(600, Watts(125), Watts(188), label="Warmup"),
        Repeat(4, (Steady(240, Watts(262), label="Main set"), Steady(180, Watts(138), label="Main set"))),
        FreeRide(300),
    ),
)


def _zones(ride: WorkoutRide) -> list[Zone | None]:
    return [step.zone for step in _view(ride, 0).steps]


def test_the_steps_are_listed_as_ridden_with_their_place_watts_and_zone() -> None:
    workout = Workout(
        "W",
        (
            Ramp(600, Watts(125), Watts(188), label="Warmup"),
            Repeat(2, (Steady(240, Watts(262), label="Main set"), Steady(180, Watts(138), label="Main set"))),
            FreeRide(300),
        ),
    )
    assert _view(WorkoutRide(workout, ftp=250), 0).steps == (
        StepView(0, 600, "Warmup", None, True, 125, 188, Zone.Z2),  # its middle, 156 W, is 62%
        StepView(600, 840, "Main set", (1, 2), False, 262, 262, Zone.Z4),
        StepView(840, 1020, "Main set", (1, 2), False, 138, 138, Zone.Z1),
        StepView(1020, 1260, "Main set", (2, 2), False, 262, 262, Zone.Z4),
        StepView(1260, 1440, "Main set", (2, 2), False, 138, 138, Zone.Z1),
        StepView(1440, 1740, None, None, False, None, None, None),
    )


def test_the_steps_watts_and_zones_follow_the_intensity_in_resistance_mode_too() -> None:
    ride = WorkoutRide(Workout("W", (Steady(60, Watts(200)), Ramp(60, Watts(100), Watts(200)))), ftp=200)
    assert _zones(ride) == [Zone.Z4, Zone.Z2]
    for _ in range(20):
        ride.nudge_intensity(up=True)
    ride.ride_resistance(40)
    assert [(step.from_w, step.to_w) for step in _view(ride, 0).steps] == [(240, 240), (120, 240)]
    assert _zones(ride) == [Zone.Z5, Zone.Z3]  # 120%, and 90% in the ramp's middle


def test_without_an_ftp_no_step_has_a_zone() -> None:
    assert set(_zones(WorkoutRide(THRESHOLD))) == {None}


def test_a_ramp_whose_ends_round_to_the_same_watts_is_still_a_ramp() -> None:
    ride = WorkoutRide(Workout("W", (Ramp(60, Watts(100), Watts(101)),)))
    for _ in range(50):
        ride.nudge_intensity(up=False)
    step = _view(ride, 0).steps[0]
    assert (step.from_w, step.to_w, step.ramp) == (50, 50, True)


def test_the_steps_are_the_same_list_until_the_intensity_changes() -> None:
    ride = WorkoutRide(THRESHOLD, ftp=250)
    steps = _view(ride, 0).steps
    _ride(ride, 0, 700)
    assert _view(ride, 700).steps is steps
    ride.nudge_intensity(up=True)
    assert _view(ride, 700).steps is not steps


def test_the_view_says_where_the_rider_is_in_the_workout() -> None:
    ride = WorkoutRide(THRESHOLD, ftp=250)
    _ride(ride, 0, 1127, Sample(power_w=262, cadence_rpm=90))
    view = _view(ride, 1127.25)
    assert (view.name, view.duration_s, view.elapsed_s, view.step_index) == ("Threshold", 2580, 1127.25, 3)
    assert (view.interval_left_s, view.ending_soon) == (133, False)  # 132.75 s, rounded up
    assert (view.paused, view.intensity_percent) == (False, 100)
    assert (view.target_w, view.target_percent_ftp, view.in_target) == (262, 105, True)


def test_the_target_is_at_the_intensity_and_moves_along_a_ramp() -> None:
    ride = WorkoutRide(THRESHOLD, ftp=250)
    for _ in range(10):
        ride.nudge_intensity(up=True)
    assert (_view(ride, 0).target_w, _view(ride, 0).target_percent_ftp) == (138, 55)
    _ride(ride, 0, 300)
    view = _view(ride, 300)
    assert (view.target_w, view.target_percent_ftp, view.intensity_percent) == (172, 69, 110)  # 156.5 W at 110%


def test_a_free_ride_step_has_no_target_and_without_an_ftp_there_is_no_percentage() -> None:
    ride = WorkoutRide(Workout("W", (Steady(10, Watts(200)), FreeRide(60))))
    assert (_view(ride, 0).target_w, _view(ride, 0).target_percent_ftp) == (200, None)
    ride = WorkoutRide(Workout("W", (Steady(10, Watts(200)), FreeRide(60))), ftp=250)
    _ride(ride, 0, 20)
    view = _view(ride, 20)
    assert (view.target_w, view.target_percent_ftp, view.in_target) == (None, None, False)


@pytest.mark.parametrize(
    ("elapsed_s", "interval_left_s", "ending_soon"),
    [
        (589, 11, False),
        (589.5, 11, False),  # 10.5 s left shows as 11
        (590, 10, True),
        (599.5, 1, True),
        (600, 240, False),
        (2400, 180, False),  # a free-ride step counts down too
        (2570, 10, True),  # and the last step warns too
    ],
)
def test_the_interval_is_ending_soon_in_its_last_10_s(
    elapsed_s: float, interval_left_s: int, ending_soon: bool
) -> None:
    ride = WorkoutRide(THRESHOLD)
    _ride(ride, 0, int(elapsed_s))
    view = _view(ride, elapsed_s)
    assert (view.interval_left_s, view.ending_soon) == (interval_left_s, ending_soon)


def test_ending_soon_holds_while_paused() -> None:
    ride = WorkoutRide(THRESHOLD)
    _ride(ride, 0, 595)
    ride.toggle_pause(595)
    assert (_view(ride, 700).paused, _view(ride, 700).ending_soon) == (True, True)


def test_once_the_workout_is_over_it_wants_nothing_more_of_the_trainer_and_has_nothing_to_show() -> None:
    ride = WorkoutRide(Workout("W", (Steady(60, Watts(200)),)))
    _ride(ride, 0, 59)
    assert ride.view(59.9) is not None
    assert (ride.view(60), ride.wanted(60)) == (None, None)


def test_a_ramp_of_no_length_is_listed_with_both_its_ends_and_skipped() -> None:
    ride = WorkoutRide(Workout("W", (Ramp(0, Watts(100), Watts(200)), Steady(60, Watts(200)))), ftp=200)
    view = _view(ride, 0)
    assert view.steps[0] == StepView(0, 0, None, None, True, 100, 200, Zone.Z2)
    assert (view.step_index, view.target_w) == (1, 200)
