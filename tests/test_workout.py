import pytest

from trainer_app.workouts.workout import (
    FreeRide,
    MissingFtp,
    Moment,
    PercentFtp,
    Ramp,
    Repeat,
    RiddenStep,
    Steady,
    Watts,
    Workout,
)


def _at(workout: Workout, seconds: float) -> Moment:
    moment = workout.at(seconds)
    assert moment is not None
    return moment


def test_a_steady_step_holds_its_target_and_counts_down() -> None:
    workout = Workout("W", (Steady(300, Watts(250)),))
    moment = _at(workout, 100)
    assert (moment.target_w, moment.time_left_s) == (250, 200)
    assert workout.duration_s == 300


@pytest.mark.parametrize(("seconds", "target_w"), [(0, 150), (300, 200), (450, 225), (599.5, 249.9166)])
def test_a_ramp_moves_evenly_from_its_start_to_its_end_target(seconds: float, target_w: float) -> None:
    workout = Workout("W", (Ramp(600, Watts(150), Watts(250)), Steady(60, Watts(250))))
    assert _at(workout, seconds).target_w == pytest.approx(target_w, abs=0.001)


def test_a_free_ride_step_has_no_target() -> None:
    workout = Workout("W", (Steady(60, Watts(200)), FreeRide(300)))
    moment = _at(workout, 90)
    assert (moment.index, moment.target_w, moment.time_left_s) == (1, None, 270)


WARMUP = Ramp(600, Watts(125), Watts(188), label="Warmup")
WORK = Steady(240, Watts(262), label="Main set")
REST = Steady(180, Watts(138), label="Main set")
COOLDOWN = Steady(300, Watts(125), label="Cooldown")
THRESHOLD = Workout("Threshold", (WARMUP, Repeat(4, (WORK, REST)), COOLDOWN))


def test_the_duration_counts_every_repetition() -> None:
    assert THRESHOLD.duration_s == 600 + 4 * (240 + 180) + 300


def test_the_steps_as_ridden_have_the_repeats_unrolled_and_say_when_each_starts() -> None:
    workout = Workout("W", (WARMUP, Repeat(2, (WORK, REST)), COOLDOWN))
    assert workout.ridden == (
        RiddenStep(WARMUP, 0, None),
        RiddenStep(WORK, 600, (1, 2)),
        RiddenStep(REST, 840, (1, 2)),
        RiddenStep(WORK, 1020, (2, 2)),
        RiddenStep(REST, 1260, (2, 2)),
        RiddenStep(COOLDOWN, 1440, None),
    )


@pytest.mark.parametrize(("seconds", "index"), [(0, 0), (599.9, 0), (600, 1), (1019, 2), (1020, 3), (2579, 9)])
def test_a_moment_says_which_of_the_steps_as_ridden_it_is_in(seconds: float, index: int) -> None:
    assert _at(THRESHOLD, seconds).index == index


def test_the_last_second_is_still_the_last_step_and_then_the_workout_is_over() -> None:
    last = _at(THRESHOLD, THRESHOLD.duration_s - 1)
    assert (last.index, last.time_left_s) == (9, 1)
    assert THRESHOLD.at(THRESHOLD.duration_s) is None
    assert THRESHOLD.at(THRESHOLD.duration_s + 60) is None


IN_PERCENT = Workout(
    "Threshold",
    (
        Ramp(600, PercentFtp(50), PercentFtp(75), label="Warmup"),
        Repeat(4, (Steady(240, PercentFtp(105), label="Main set"), Steady(180, Watts(150), label="Main set"))),
        FreeRide(300, label="Cooldown"),
    ),
)


def test_percent_of_ftp_becomes_watts_with_the_riders_ftp() -> None:
    assert IN_PERCENT.in_watts(240) == Workout(
        "Threshold",
        (
            Ramp(600, Watts(120), Watts(180), label="Warmup"),
            Repeat(4, (Steady(240, Watts(252), label="Main set"), Steady(180, Watts(150), label="Main set"))),
            FreeRide(300, label="Cooldown"),
        ),
    )


def test_percent_of_ftp_rounds_to_the_nearest_watt() -> None:
    assert Workout("W", (Steady(60, PercentFtp(55)),)).in_watts(251).items == (Steady(60, Watts(138)),)


def test_a_workout_in_percent_of_ftp_is_refused_without_an_ftp() -> None:
    with pytest.raises(MissingFtp, match="FTP is missing"):
        IN_PERCENT.in_watts(None)


def test_a_workout_in_watts_needs_no_ftp() -> None:
    assert THRESHOLD.in_watts(None) == THRESHOLD
