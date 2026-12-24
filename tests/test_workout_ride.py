import pytest

from trainer_app.modes import Erg, Resistance
from trainer_app.readings import Sample
from trainer_app.workout import FreeRide, Ramp, Repeat, Steady, Watts, Workout
from trainer_app.workout_ride import WorkoutRide

PEDALLING = Sample(power_w=200, cadence_rpm=90)
STOPPED = Sample(power_w=0, cadence_rpm=0)


def _ride(ride: WorkoutRide, from_s: int, to_s: int, sample: Sample = PEDALLING) -> None:
    """Records the power and cadence shown once a second, as the app does."""
    for at in range(from_s, to_s + 1):
        ride.record(at, sample)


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


def test_intensity_scales_the_target_by_1_percent_a_step_between_50_and_150_percent() -> None:
    ride = WorkoutRide(Workout("W", (Steady(600, Watts(250)),)))
    for _ in range(5):
        ride.change_intensity(up=True)
    assert (ride.intensity_percent, ride.wanted(0)) == (105, Erg(262))
    for _ in range(100):
        ride.change_intensity(up=False)
    assert (ride.intensity_percent, ride.wanted(0)) == (50, Erg(125))
    for _ in range(200):
        ride.change_intensity(up=True)
    assert (ride.intensity_percent, ride.wanted(0)) == (150, Erg(375))


def test_a_free_ride_step_wants_the_last_resistance_the_rider_set_and_erg_after_it() -> None:
    ride = WorkoutRide(Workout("W", (FreeRide(60), Steady(60, Watts(200)), FreeRide(60))))
    _ride(ride, 0, 10)
    assert ride.wanted(10) == Resistance(0)
    ride.set_resistance(35)
    _ride(ride, 11, 70)
    assert ride.wanted(70) == Erg(200)
    _ride(ride, 71, 130)
    assert ride.wanted(130) == Resistance(35)


def test_in_resistance_mode_the_workout_keeps_running_as_guidance_until_the_rider_follows_it_in_erg_again() -> None:
    ride = WorkoutRide(Workout("W", (Steady(60, Watts(200)), FreeRide(60), Steady(60, Watts(300)))))
    assert ride.keys_change_intensity(0)
    ride.ride_resistance(40)
    _ride(ride, 0, 130)
    assert (ride.wanted(130), ride.target_w(130), ride.keys_change_intensity(130)) == (Resistance(40), 300, False)
    ride.follow_in_erg()
    assert (ride.wanted(130), ride.keys_change_intensity(130)) == (Erg(300), True)


def test_in_a_free_ride_step_the_keys_change_the_resistance() -> None:
    ride = WorkoutRide(Workout("W", (FreeRide(60), Steady(60, Watts(200)))))
    assert (ride.target_w(0), ride.keys_change_intensity(0)) == (None, False)


def test_in_target_while_the_3_s_average_of_the_power_shown_is_within_5_percent_of_the_target() -> None:
    ride = WorkoutRide(Workout("W", (Steady(60, Watts(250)), FreeRide(60))))
    _ride(ride, 0, 10, Sample(power_w=238, cadence_rpm=90))  # 4.8% under
    assert ride.in_target(10) is True
    _ride(ride, 11, 11, Sample(power_w=180, cadence_rpm=90))  # (238 + 238 + 180) / 3 = 219
    assert ride.in_target(11) is False
    _ride(ride, 12, 13, Sample(power_w=262, cadence_rpm=90))  # (180 + 262 + 262) / 3 = 235
    assert ride.in_target(13) is False
    _ride(ride, 14, 14, Sample(power_w=262, cadence_rpm=90))
    assert ride.in_target(14) is True
    _ride(ride, 15, 70)
    assert ride.in_target(70) is None  # no target to be in


THRESHOLD = Workout(
    "Threshold",
    (
        Ramp(600, Watts(125), Watts(188), label="Warmup"),
        Repeat(4, (Steady(240, Watts(262), label="Main set"), Steady(180, Watts(138), label="Main set"))),
        FreeRide(300),
    ),
)


@pytest.mark.parametrize(
    ("elapsed_s", "line"),
    [
        (300, "Warmup · 156 W (62%) ramping to 188 W · 5:00 left · next 4:00 at 262 W"),
        (1127, "Main set 2/4 · 262 W (105%) · 2:13 left · next 3:00 at 138 W"),
        (2279, "Main set 4/4 · 138 W (55%) · 0:01 left · next 5:00 free ride"),
        (2400, "free ride · 3:00 left"),
    ],
)
def test_the_workout_line_says_where_the_rider_is_and_what_comes_next(elapsed_s: int, line: str) -> None:
    ride = WorkoutRide(THRESHOLD, ftp=250)
    _ride(ride, 0, elapsed_s)
    assert ride.line(elapsed_s) == line


def test_the_workout_line_shows_targets_at_the_intensity_and_without_ftp_in_watts_only() -> None:
    ride = WorkoutRide(THRESHOLD)
    ride.change_intensity(up=True)
    _ride(ride, 0, 1127)
    assert ride.line(1127) == "Main set 2/4 · 265 W · 2:13 left · next 3:00 at 139 W"


def test_the_clock_line_shows_elapsed_and_total_time_and_says_when_paused_and_the_intensity_is_not_100() -> None:
    ride = WorkoutRide(THRESHOLD)
    assert ride.clock_line(0) == "0:00 / 43:00 · paused"
    _ride(ride, 0, 1127)
    assert ride.clock_line(1127) == "18:47 / 43:00"
    ride.change_intensity(up=False)
    ride.toggle_pause(1127)
    assert ride.clock_line(1130) == "18:47 / 43:00 · paused · intensity 99%"


def test_once_the_workout_is_over_it_wants_nothing_more_of_the_trainer_and_says_so() -> None:
    ride = WorkoutRide(Workout("W", (Steady(60, Watts(200)),)))
    _ride(ride, 0, 70)
    assert (ride.wanted(70), ride.target_w(70), ride.in_target(70), ride.line(70)) == (None, None, None, "Workout done")
    assert ride.done(70)
