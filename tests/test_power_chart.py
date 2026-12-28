from trainer_app import ftms
from trainer_app.power_chart import Bar, Block, Chart, drawing
from trainer_app.readings import Sample, Source
from trainer_app.ride_control import RideControl
from trainer_app.trainer import Capabilities
from trainer_app.workout import FreeRide, Ramp, Repeat, Steady, Watts, Workout

TRAINER = Capabilities(resistance=ftms.ResistanceRange(0, 200, 1), power=ftms.PowerRange(0, 900))
WORKOUT = Workout(
    "Test",
    (
        Ramp(600, Watts(100), Watts(200)),
        Repeat(2, (Steady(300, Watts(250)), Steady(120, Watts(120)))),
        FreeRide(300),
    ),
)


def _workout_control(workout: Workout = WORKOUT) -> RideControl:
    control = RideControl(at=0, workout=workout)
    control.trainer_connected(TRAINER, at=0)
    return control


def test_a_workouts_chart_spans_the_workout_with_a_block_per_target_and_a_gap_for_free_ride() -> None:
    chart = _workout_control().view(0).chart
    assert (chart.x_min, chart.x_max) == (0, 1740)
    assert chart.target == (
        Block(0, 600, 100, 200),
        Block(600, 900, 250, 250),
        Block(900, 1020, 120, 120),
        Block(1020, 1320, 250, 250),
        Block(1320, 1440, 120, 120),
    )


def _pedal(control: RideControl, from_s: float, to_s: float, power_w: float, step_w: float = 0.0) -> None:
    """Trainer samples every 0.5 s from `from_s` to `to_s`, at `power_w` going up by `step_w` each sample.

    Ticks on every whole second, as the ride does."""
    at = from_s
    while at <= to_s:
        control.record(Source.TRAINER, Sample(power_w=power_w, cadence_rpm=90), at)
        if at.is_integer():
            control.tick(at)
        at, power_w = at + 0.5, power_w + step_w


def test_the_power_line_has_a_point_per_workout_second_averaging_the_last_3_s_and_none_while_paused() -> None:
    control = _workout_control()
    _pedal(control, 0, 4, power_w=100, step_w=10)  # the workout clock starts on the first pedal stroke
    control.toggle_pause(at=4)
    _pedal(control, 4.5, 8, power_w=200)
    assert control.view(8).chart.power == ((1, 110), (2, 120), (3, 135), (4, 155))


def test_now_is_the_workout_clock_in_whole_seconds_and_the_y_axis_has_headroom_over_targets_and_power() -> None:
    control = _workout_control()
    _pedal(control, 0, 4, power_w=100)
    chart = control.view(4.7).chart
    assert (chart.now, chart.y_max) == (4, 300)  # 120% of the 250 W steps, over 100 W of power


def test_the_targets_follow_the_intensity_and_the_y_axis_only_grows() -> None:
    control = _workout_control()
    _pedal(control, 0, 4, power_w=100)
    control.nudge(True, at=4)
    assert control.view(4).chart.y_max == 302.4  # 120% of 252 W
    control.nudge(False, at=4)
    control.nudge(False, at=4)
    chart = control.view(4).chart
    assert (chart.target[:2], chart.y_max) == ((Block(0, 600, 99, 198), Block(600, 900, 248, 248)), 302.4)
    _pedal(control, 4.5, 8, power_w=400)
    assert control.view(8).chart.y_max == 480


def _free_control(at: float) -> RideControl:
    control = RideControl(at=at)
    control.trainer_connected(TRAINER, at=at)
    return control


def test_without_a_workout_the_chart_rolls_over_the_last_10_minutes_with_gaps_where_no_power_came_in() -> None:
    control = _free_control(at=100)  # the app started at 100
    _pedal(control, 100, 103, power_w=200)
    for at in range(104, 111):
        control.tick(at)
    chart = control.view(110).chart
    assert (chart.x_min, chart.x_max, chart.target, chart.now, chart.y_max) == (0, 600, (), None, 240)
    assert chart.power == ((1, 200), (2, 200), (3, 200), (4, 200), (5, 200)) + tuple((s, None) for s in range(6, 11))


def test_the_rolling_chart_keeps_10_minutes_and_its_y_axis_follows_the_power_in_them() -> None:
    control = _free_control(at=0)
    _pedal(control, 0, 60, power_w=500)
    _pedal(control, 60.5, 700, power_w=200)
    chart = control.view(700).chart
    assert (chart.x_min, chart.x_max, chart.y_max) == (100, 700, 240)
    assert (chart.power[0], chart.power[-1], len(chart.power)) == ((100, 200), (700, 200), 601)


def test_with_no_power_at_all_the_rolling_chart_still_has_a_y_axis() -> None:
    assert _free_control(at=0).view(0).chart.y_max == 120  # 120% of 100 W


def test_once_the_workout_is_over_the_chart_rolls_over_the_last_10_minutes_ridden() -> None:
    control = _workout_control(Workout("Short", (Steady(5, Watts(200)),)))
    _pedal(control, 0, 10, power_w=150)
    chart = control.view(10).chart
    assert (chart.x_min, chart.x_max, chart.target, chart.now) == (0, 600, (), None)
    assert chart.power == tuple((s, 150) for s in range(1, 11))


def _chart(target: tuple[Block, ...] = (), power: tuple[tuple[float, float | None], ...] = ()) -> Chart:
    return Chart(0, 100, target, power, now=42, y_max=300)


def test_a_steady_step_is_drawn_as_one_bar_and_a_ramp_as_a_staircase_of_one_bar_per_column() -> None:
    drawn = drawing(_chart(target=(Block(0, 20, 100, 200), Block(20, 50, 250, 250))), columns=10)  # 10 s a column
    assert drawn.bars == (Bar(5, 10, 125), Bar(15, 10, 175), Bar(35, 30, 250))
    assert (drawn.x_min, drawn.x_max, drawn.y_max, drawn.now) == (0, 100, 300, 42)


def test_the_power_is_averaged_over_each_half_column_and_one_without_power_breaks_the_line() -> None:
    power = tuple((s, 190 if s == 9 else 100) for s in range(1, 20)) + tuple((s, None) for s in range(20, 30))
    drawn = drawing(_chart(power=(*power, (30, 300))), columns=5)  # 20 s a column: a point each 10 s
    assert drawn.lines == (((5, 110), (15, 100)), ((35, 300),))


def test_with_half_a_column_a_second_or_less_each_point_is_drawn() -> None:
    drawn = drawing(_chart(power=((1, 100), (2, None), (3, 120), (4, 130))), columns=200)
    assert drawn.lines == (((1, 100),), ((3, 120), (4, 130)))


def test_the_x_axis_has_at_most_8_ticks_on_round_minutes() -> None:
    def ticks(x_min: float, x_max: float) -> tuple[float, ...]:
        return drawing(Chart(x_min, x_max, (), (), now=None, y_max=120), columns=200).x_ticks

    assert ticks(0, 1740) == (0, 300, 600, 900, 1200, 1500)  # a 29 min workout: every 5 min
    assert ticks(0, 10800) == (0, 1800, 3600, 5400, 7200, 9000, 10800)  # 3 h: every 30 min
    assert ticks(100, 700) == (120, 240, 360, 480, 600)  # the rolling 10 minutes: every 2 min


def test_the_drawing_says_how_high_the_target_is_under_any_point_none_in_a_gap_and_the_later_bar_where_two_meet() -> (
    None
):
    drawn = drawing(_chart(target=(Block(0, 20, 100, 200), Block(40, 50, 250, 250))), columns=10)
    assert [drawn.target_w_at(x) for x in (3, 10, 12, 30, 45, 50.1)] == [125, 175, 175, None, 250, None]
