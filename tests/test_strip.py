import pytest
from fakes import FREE_RIDE

from trainer_app.gui.strip import power_lines, span_s, top_w
from trainer_app.riding.scaled_workout import ScaledWorkout
from trainer_app.workouts.workout import FreeRide, Steady, Watts, Workout


@pytest.mark.parametrize(("elapsed_s", "minutes"), [(0, 30), (1799.9, 30), (1800, 35), (2099, 35), (2100, 40)])
def test_in_the_default_ride_the_strip_is_30_minutes_and_grows_by_5_when_the_clock_reaches_its_end(
    elapsed_s: float, minutes: int
) -> None:
    assert span_s(elapsed_s, FREE_RIDE.view(elapsed_s)) == minutes * 60


@pytest.mark.parametrize(("elapsed_s", "minutes"), [(0, 50), (2999, 50), (3000, 55), (3299, 55), (3300, 60)])
def test_a_workout_fills_the_strip_and_each_extension_adds_5_minutes(elapsed_s: float, minutes: int) -> None:
    workout = ScaledWorkout(Workout("W", (Steady(3000, Watts(200)),))).view(elapsed_s)
    assert span_s(elapsed_s, workout) == minutes * 60


def test_with_fewer_seconds_than_pixels_the_line_has_a_point_at_each_second() -> None:
    assert power_lines((100, 150, 200), span_s=6, width_px=60) == [[(0, 100), (10, 150), (20, 200)]]


def test_with_more_seconds_than_pixels_the_line_has_one_averaged_point_a_pixel() -> None:
    assert power_lines((100, 200, 300, 500, 50), span_s=8, width_px=4) == [[(0, 150), (1, 400), (2, 50)]]


def test_the_line_breaks_where_no_power_came_in() -> None:
    history = (100, 100, None, None, 200, None, 300, 300)
    assert power_lines(history, span_s=8, width_px=8) == [[(0, 100), (1, 100)], [(4, 200)], [(6, 300), (7, 300)]]
    assert power_lines(history, span_s=8, width_px=4) == [[(0, 100)], [(2, 200), (3, 300)]]


def test_the_highest_target_and_the_highest_power_both_fit() -> None:
    workout = ScaledWorkout(Workout("W", (Steady(60, Watts(200)), FreeRide(60)))).view(0)
    assert top_w((), FREE_RIDE.view(0)) == 100
    assert top_w((), workout) == 200
    assert top_w((150, None, 320), workout) == 320
