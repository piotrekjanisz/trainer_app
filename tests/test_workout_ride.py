import pytest

from trainer_app.modes import Erg, Resistance
from trainer_app.power_zone import Zone
from trainer_app.workout import FreeRide, Ramp, Repeat, Steady, Watts, Workout
from trainer_app.workout_ride import StepView, WorkoutRide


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
    assert ride.wanted(10) == Resistance(0)
    for _ in range(3):
        ride.nudge_resistance(up=True, trainer_step_percent=10)  # moves by the trainer's coarser step
    assert (ride.wanted(70), ride.intensity_percent) == (Erg(200), 100)
    assert ride.wanted(130) == Resistance(30)


def test_in_resistance_mode_the_workout_keeps_running_as_guidance_until_the_rider_follows_it_in_erg_again() -> None:
    ride = WorkoutRide(Workout("W", (Steady(60, Watts(200)), FreeRide(60), Steady(60, Watts(300)))))
    ride.ride_resistance(40)
    ride.nudge_resistance(up=True)
    assert (ride.wanted(130), ride.target_w(130), ride.follows_erg) == (Resistance(41), 300, False)
    ride.follow_in_erg()
    ride.nudge_intensity(up=True)
    assert (ride.wanted(130), ride.follows_erg) == (Erg(303), True)  # 300 W at 101%


THRESHOLD = Workout(
    "Threshold",
    (
        Ramp(600, Watts(125), Watts(188), label="Warmup"),
        Repeat(4, (Steady(240, Watts(262), label="Main set"), Steady(180, Watts(138), label="Main set"))),
        FreeRide(300),
    ),
)


def _zones(ride: WorkoutRide) -> list[Zone | None]:
    return [step.zone for step in ride.view(0).steps]


def test_the_steps_are_listed_as_ridden_with_their_place_watts_and_zone() -> None:
    workout = Workout(
        "W",
        (
            Ramp(600, Watts(125), Watts(188), label="Warmup"),
            Repeat(2, (Steady(240, Watts(262), label="Main set"), Steady(180, Watts(138), label="Main set"))),
            FreeRide(300),
        ),
    )
    assert WorkoutRide(workout, ftp=250).view(0).steps == (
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
    assert [(step.from_w, step.to_w) for step in ride.view(0).steps] == [(240, 240), (120, 240)]
    assert _zones(ride) == [Zone.Z5, Zone.Z3]  # 120%, and 90% in the ramp's middle


def test_without_an_ftp_no_step_has_a_zone() -> None:
    assert set(_zones(WorkoutRide(THRESHOLD))) == {None}


def test_a_ramp_whose_ends_round_to_the_same_watts_is_still_a_ramp() -> None:
    ride = WorkoutRide(Workout("W", (Ramp(60, Watts(100), Watts(101)),)))
    for _ in range(50):
        ride.nudge_intensity(up=False)
    step = ride.view(0).steps[0]
    assert (step.from_w, step.to_w, step.ramp) == (50, 50, True)


def test_the_steps_are_the_same_list_until_the_intensity_changes() -> None:
    ride = WorkoutRide(THRESHOLD, ftp=250)
    steps = ride.view(0).steps
    assert ride.view(700).steps is steps
    ride.nudge_intensity(up=True)
    assert ride.view(700).steps is not steps


def test_the_view_says_where_the_rider_is_in_the_workout() -> None:
    ride = WorkoutRide(THRESHOLD, ftp=250)
    view = ride.view(1127.25)
    assert (view.name, view.duration_s, view.step_index) == ("Threshold", 2580, 3)
    assert (view.interval_left_s, view.ending_soon) == (133, False)  # 132.75 s, rounded up
    assert (view.over, view.intensity_percent) == (False, 100)
    assert (ride.target_w(1127.25), view.target_percent_ftp) == (262, 105)


def test_the_target_is_at_the_intensity_and_moves_along_a_ramp() -> None:
    ride = WorkoutRide(THRESHOLD, ftp=250)
    for _ in range(10):
        ride.nudge_intensity(up=True)
    assert (ride.target_w(0), ride.view(0).target_percent_ftp) == (138, 55)
    view = ride.view(300)
    assert (ride.target_w(300), view.target_percent_ftp, view.intensity_percent) == (172, 69, 110)  # 156.5 W at 110%


def test_a_free_ride_step_has_no_target_and_without_an_ftp_there_is_no_percentage() -> None:
    ride = WorkoutRide(Workout("W", (Steady(10, Watts(200)), FreeRide(60))))
    assert (ride.target_w(0), ride.view(0).target_percent_ftp) == (200, None)
    ride = WorkoutRide(Workout("W", (Steady(10, Watts(200)), FreeRide(60))), ftp=250)
    view = ride.view(20)
    assert (ride.target_w(20), view.target_percent_ftp) == (None, None)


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
    view = ride.view(elapsed_s)
    assert (view.interval_left_s, view.ending_soon) == (interval_left_s, ending_soon)


def test_a_ramp_of_no_length_is_listed_with_both_its_ends_and_skipped() -> None:
    ride = WorkoutRide(Workout("W", (Ramp(0, Watts(100), Watts(200)), Steady(60, Watts(200)))), ftp=200)
    view = ride.view(0)
    assert view.steps[0] == StepView(0, 0, None, None, True, 100, 200, Zone.Z2)
    assert (view.step_index, ride.target_w(0)) == (1, 200)


def test_after_the_workout_its_steps_stay_and_extensions_of_5_minutes_count_down_one_after_another() -> None:
    ride = WorkoutRide(Workout("W", (Steady(60, Watts(200)),)))
    assert ride.view(59.9).over is False
    view = ride.view(60)
    assert (view.over, view.step_index, view.interval_left_s, view.duration_s) == (True, None, 300, 60)
    assert view.steps == ride.view(0).steps
    assert (ride.wanted(60), ride.target_w(60), view.target_percent_ftp) == (None, None, None)
    assert [ride.view(at).interval_left_s for at in (60.5, 359.5, 360, 700)] == [300, 1, 300, 260]


def test_an_extension_never_warns_that_it_ends() -> None:
    ride = WorkoutRide(Workout("W", (Steady(60, Watts(200)),)))
    assert ride.view(59).ending_soon is True
    assert ride.view(355).ending_soon is False
