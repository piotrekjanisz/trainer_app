"""The terminal's text for each state of the ride, without a screen."""

import pytest

from trainer_app import ftms
from trainer_app.modes import Erg, Resistance
from trainer_app.readings import Sample, Source
from trainer_app.ride_control import RideControl
from trainer_app.trainer import Capabilities
from trainer_app.tui import clock, states_line, target_line
from trainer_app.workout import FreeRide, Ramp, Repeat, Steady, Watts, Workout

TRAINER = Capabilities(resistance=ftms.ResistanceRange(0, 200, 1), power=ftms.PowerRange(0, 900))


def _target(control: RideControl, at: float) -> str:
    return target_line(control.view(at))


def _states(control: RideControl, at: float) -> str:
    workout = control.view(at).workout
    assert workout is not None
    return states_line(workout)


def _clocks(control: RideControl, at: float) -> tuple[str, str, str]:
    """Interval left, elapsed and the workout's duration."""
    workout = control.view(at).workout
    assert workout is not None
    return clock(workout.interval_left_s), clock(workout.elapsed_s), clock(workout.duration_s)


def _connected(workout: Workout | None = None, ftp: int | None = None) -> RideControl:
    control = RideControl(at=0, workout=workout, ftp=ftp)
    control.trainer_connected(TRAINER, at=0)
    return control


def _settle(control: RideControl, at: float) -> None:
    """The trainer takes on whatever it is sent."""
    while (write := control.next_write(at)) is not None:
        control.write_finished(write, write.target)


def _ride(control: RideControl, from_s: int, to_s: int, meter: bool = False) -> None:
    """Pedals at a steady 200 W, which a power meter reads as 194 W, one second at a time."""
    for at in range(from_s, to_s + 1):
        control.record(Source.TRAINER, Sample(power_w=200, cadence_rpm=90), at)
        if meter:
            control.record(Source.POWER_METER, Sample(power_w=194, cadence_rpm=90), at)
        control.tick(at)
        _settle(control, at)


def test_before_a_mode_is_picked_the_target_is_free_ride() -> None:
    assert _target(_connected(), 0) == "Target: free ride"


@pytest.mark.parametrize(
    ("mode", "line"), [(Erg(200), "Target: ERG 200 W"), (Resistance(40), "Target: resistance 40%")]
)
def test_a_target_is_followed_by_dots_until_the_trainer_has_taken_it_on(mode: Erg | Resistance, line: str) -> None:
    control = _connected()
    control.target(mode, at=0)
    assert _target(control, 0) == f"{line} ..."
    _settle(control, 0)
    assert _target(control, 0) == line


def test_an_erg_target_corrected_by_power_match_is_matched() -> None:
    control = _connected()
    control.target(Erg(200), at=0)
    _ride(control, 0, 80, meter=True)
    assert _target(control, 80) == "Target: ERG 200 W · matched"
    control.nudge_power(up=True, at=80)
    assert _target(control, 80) == "Target: ERG 205 W · matched ..."
    control.target(Resistance(40), at=80)
    _settle(control, 80)
    assert _target(control, 80) == "Target: resistance 40%"


def test_without_a_trainer_a_target_is_not_matched() -> None:
    control = _connected()
    control.target(Erg(200), at=0)
    _ride(control, 0, 80, meter=True)
    control.trainer_lost()
    assert _target(control, 80) == "Target: ERG 200 W ..."


THRESHOLD = Workout(
    "Threshold",
    (
        Ramp(600, Watts(125), Watts(188), label="Warmup"),
        Repeat(4, (Steady(240, Watts(262), label="Main set"), Steady(180, Watts(138), label="Main set"))),
        FreeRide(300),
    ),
)
UNLABELLED = Workout("U", (Steady(60, Watts(200)), Ramp(60, Watts(150), Watts(250)), FreeRide(60, label="Easy")))


@pytest.mark.parametrize(
    ("workout", "at", "line"),
    [
        (THRESHOLD, 300, "Warmup · 156 W (62%) ramping to 188 W · next 4:00 at 262 W"),
        (THRESHOLD, 1127, "Main set 2/4 · 262 W (105%) · next 3:00 at 138 W"),
        (THRESHOLD, 2279, "Main set 4/4 · 138 W (55%) · next 5:00 free ride"),
        (THRESHOLD, 2400, "free ride · resistance 0%"),
        (UNLABELLED, 0, "200 W (80%) · next 1:00 ramp 150-250 W"),
        (UNLABELLED, 90, "200 W (80%) ramping to 250 W · next 1:00 free ride"),
        (UNLABELLED, 130, "Easy · free ride · resistance 0%"),
    ],
)
def test_the_workout_line_says_where_the_rider_is_and_what_comes_next(workout: Workout, at: int, line: str) -> None:
    control = _connected(workout, ftp=250)
    _ride(control, 0, at)
    assert _target(control, at) == line


def test_the_workout_line_shows_targets_at_the_intensity_and_without_ftp_in_watts_only() -> None:
    control = _connected(THRESHOLD)
    control.nudge_power(up=True, at=0)
    _ride(control, 0, 1127)
    assert _target(control, 1127) == "Main set 2/4 · 265 W · next 3:00 at 139 W"


def test_a_ramp_shows_both_its_ends_at_the_intensity() -> None:
    control = _connected(UNLABELLED)
    for _ in range(10):
        control.nudge_power(up=False, at=0)
    _ride(control, 0, 0)
    assert _target(control, 0) == "180 W · next 1:00 ramp 135-225 W"
    _ride(control, 1, 60)
    assert _target(control, 60) == "135 W ramping to 225 W · next 1:00 free ride"


def test_the_workout_line_ends_in_matched_or_the_resistance_but_never_in_dots() -> None:
    control = _connected(Workout("W", (Steady(600, Watts(200)),)), ftp=250)
    assert _target(control, 0) == "200 W (80%)"  # not taken on yet
    _ride(control, 0, 80, meter=True)
    assert _target(control, 80) == "200 W (80%) · matched"
    control.target(Resistance(40), at=80)
    assert _target(control, 80) == "200 W (80%) · resistance 40%"  # not taken on yet


def test_the_states_line_says_when_paused_and_the_intensity_is_not_100() -> None:
    control = _connected(THRESHOLD)
    assert _states(control, 0) == "paused"  # until the first pedal stroke
    _ride(control, 0, 10)
    assert _states(control, 10) == ""
    control.nudge_power(up=False, at=10)
    assert _states(control, 10) == "intensity 99%"
    control.toggle_pause(at=10)
    assert _states(control, 12) == "paused · intensity 99%"


def test_the_clocks_round_the_interval_up_and_the_elapsed_time_down() -> None:
    control = _connected(THRESHOLD)
    assert _clocks(control, 0) == ("10:00", "0:00", "43:00")
    _ride(control, 0, 1127)
    assert _clocks(control, 1127) == ("2:13", "18:47", "43:00")
    assert _clocks(control, 1127.4) == ("2:13", "18:47", "43:00")


def test_the_clocks_show_hours_from_an_hour() -> None:
    control = _connected(Workout("Long", (Steady(3725, Watts(150)),)))
    assert _clocks(control, 0) == ("1:02:05", "0:00", "1:02:05")


def test_a_workout_is_done_until_the_rider_picks_a_target() -> None:
    control = _connected(Workout("W", (Steady(60, Watts(200)),)))
    _ride(control, 0, 60)
    assert _target(control, 60) == "Workout done"
    control.nudge_power(up=True, at=60)
    assert _target(control, 60) == "Target: ERG 205 W ..."


def test_workout_done_says_nothing_of_power_match_or_a_target_not_taken_on() -> None:
    control = _connected(Workout("W", (Steady(80, Watts(200)),)))
    _ride(control, 0, 80, meter=True)
    control.trainer_lost()
    assert _target(control, 80) == "Workout done"
