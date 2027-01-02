import pytest

from trainer_app.riding.scaled_workout import ScaledWorkout, StepView
from trainer_app.workouts.power_zone import Zone
from trainer_app.workouts.workout import FreeRide, Ramp, Repeat, Steady, Watts, Workout


def _nudged(workout: ScaledWorkout, times: int, up: bool = True) -> ScaledWorkout:
    for _ in range(times):
        workout = workout.nudged(up)
    return workout


def test_the_intensity_changes_by_1_percent_between_50_and_150_percent() -> None:
    at_100 = ScaledWorkout(Workout("W", (Steady(600, Watts(250)),)))
    workout = _nudged(at_100, 5)
    assert (workout.intensity_percent, workout.target_w(0)) == (105, 262)
    workout = _nudged(workout, 100, up=False)
    assert (workout.intensity_percent, workout.target_w(0)) == (50, 125)
    workout = _nudged(workout, 200)
    assert (workout.intensity_percent, workout.target_w(0)) == (150, 375)
    assert (at_100.intensity_percent, at_100.target_w(0)) == (100, 250)


THRESHOLD = Workout(
    "Threshold",
    (
        Ramp(600, Watts(125), Watts(188), label="Warmup"),
        Repeat(4, (Steady(240, Watts(262), label="Main set"), Steady(180, Watts(138), label="Main set"))),
        FreeRide(300),
    ),
)


def _zones(scaled: ScaledWorkout) -> list[Zone | None]:
    return [step.zone for step in scaled.view(0).steps]


def test_the_steps_are_listed_as_ridden_with_their_place_watts_and_zone() -> None:
    assert ScaledWorkout(THRESHOLD, ftp=250).view(0).steps == (
        StepView(0, 600, "Warmup", None, True, 125, 188, Zone.Z2),  # its middle, 156 W, is 62%
        StepView(600, 840, "Main set", (1, 4), False, 262, 262, Zone.Z4),
        StepView(840, 1020, "Main set", (1, 4), False, 138, 138, Zone.Z1),
        StepView(1020, 1260, "Main set", (2, 4), False, 262, 262, Zone.Z4),
        StepView(1260, 1440, "Main set", (2, 4), False, 138, 138, Zone.Z1),
        StepView(1440, 1680, "Main set", (3, 4), False, 262, 262, Zone.Z4),
        StepView(1680, 1860, "Main set", (3, 4), False, 138, 138, Zone.Z1),
        StepView(1860, 2100, "Main set", (4, 4), False, 262, 262, Zone.Z4),
        StepView(2100, 2280, "Main set", (4, 4), False, 138, 138, Zone.Z1),
        StepView(2280, 2580, None, None, False, None, None, None),
    )


def test_the_steps_watts_and_zones_follow_the_intensity() -> None:
    scaled = ScaledWorkout(Workout("W", (Steady(60, Watts(200)), Ramp(60, Watts(100), Watts(200)))), ftp=200)
    assert _zones(scaled) == [Zone.Z4, Zone.Z2]
    scaled = _nudged(scaled, 20)
    assert [(step.from_w, step.to_w) for step in scaled.view(0).steps] == [(240, 240), (120, 240)]
    assert _zones(scaled) == [Zone.Z5, Zone.Z3]  # 120%, and 90% in the ramp's middle


def test_without_an_ftp_no_step_has_a_zone() -> None:
    assert set(_zones(ScaledWorkout(THRESHOLD))) == {None}


def test_a_ramp_whose_ends_round_to_the_same_watts_is_still_a_ramp() -> None:
    scaled = ScaledWorkout(Workout("W", (Ramp(60, Watts(100), Watts(101)),)))
    scaled = _nudged(scaled, 50, up=False)
    step = scaled.view(0).steps[0]
    assert (step.from_w, step.to_w, step.ramp) == (50, 50, True)


def test_the_steps_are_the_same_list_until_the_intensity_changes() -> None:
    scaled = ScaledWorkout(THRESHOLD, ftp=250)
    steps = scaled.view(0).steps
    assert scaled.view(700).steps is steps
    scaled = scaled.nudged(up=True)
    assert scaled.view(700).steps is not steps


def test_the_view_says_where_the_rider_is_in_the_workout() -> None:
    scaled = ScaledWorkout(THRESHOLD, ftp=250)
    view = scaled.view(1127.25)
    assert (view.name, view.duration_s, view.step_index) == ("Threshold", 2580, 3)
    assert (view.interval_left_s, view.ending_soon) == (133, False)  # 132.75 s, rounded up
    assert (view.over, view.intensity_percent) == (False, 100)
    assert scaled.target_w(1127.25) == 262


def test_the_target_is_at_the_intensity_and_moves_along_a_ramp() -> None:
    scaled = ScaledWorkout(THRESHOLD, ftp=250)
    scaled = _nudged(scaled, 10)
    assert scaled.target_w(0) == 138
    view = scaled.view(300)
    assert (scaled.target_w(300), view.intensity_percent) == (172, 110)  # 156.5 W at 110%


def test_a_free_ride_step_has_no_target() -> None:
    scaled = ScaledWorkout(Workout("W", (Steady(10, Watts(200)), FreeRide(60))))
    assert (scaled.target_w(9), scaled.target_w(20), scaled.over(20)) == (200, None, False)


@pytest.mark.parametrize(
    ("elapsed_s", "interval_left_s", "ending_soon"),
    [
        (589, 11, False),
        (589.5, 11, False),  # 10.5 s left shows as 11
        (590, 10, True),
        (599.5, 1, True),
        (600, 240, False),
        (2400, 180, False),  # a free-ride step counts down too
        (2275, 5, True),  # into a free-ride step
        (2570, 10, False),  # out of one, into an Extension
    ],
)
def test_the_interval_is_ending_soon_in_its_last_10_s(
    elapsed_s: float, interval_left_s: int, ending_soon: bool
) -> None:
    scaled = ScaledWorkout(THRESHOLD)
    view = scaled.view(elapsed_s)
    assert (view.interval_left_s, view.ending_soon) == (interval_left_s, ending_soon)


def test_a_free_ride_step_warns_only_when_the_next_step_has_a_target() -> None:
    steps = (FreeRide(60), FreeRide(60), Ramp(0, Watts(100), Watts(200)), Steady(60, Watts(200)))
    scaled = ScaledWorkout(Workout("W", steps))
    assert [scaled.view(at).ending_soon for at in (55, 109, 110, 175)] == [False, False, True, True]


def test_a_ramp_of_no_length_is_listed_with_both_its_ends_and_skipped() -> None:
    scaled = ScaledWorkout(Workout("W", (Ramp(0, Watts(100), Watts(200)), Steady(60, Watts(200)))), ftp=200)
    view = scaled.view(0)
    assert view.steps[0] == StepView(0, 0, None, None, True, 100, 200, Zone.Z2)
    assert (view.step_index, scaled.target_w(0)) == (1, 200)


def test_after_the_workout_its_steps_stay_and_extensions_of_5_minutes_count_down_one_after_another() -> None:
    scaled = ScaledWorkout(Workout("W", (Steady(60, Watts(200)),)))
    assert scaled.view(59.9).over is False
    view = scaled.view(60)
    assert (view.over, view.step_index, view.interval_left_s, view.duration_s) == (True, None, 300, 60)
    assert view.steps == scaled.view(0).steps
    assert (scaled.over(59.9), scaled.over(60), scaled.target_w(60)) == (False, True, None)
    assert [scaled.view(at).interval_left_s for at in (60.5, 359.5, 360, 700)] == [300, 1, 300, 260]


def test_an_extension_never_warns_that_it_ends() -> None:
    scaled = ScaledWorkout(Workout("W", (Steady(60, Watts(200)),)))
    assert scaled.view(59).ending_soon is True
    assert scaled.view(355).ending_soon is False
