"""What the ride screen says for each state of the ride, without a window."""

from collections.abc import Mapping
from dataclasses import replace

import pytest
from fakes import FREE_RIDE

from trainer_app.devices.link import Connected, Looking, Retrying, Status
from trainer_app.gui.screen import Action, Button, DeviceLine, Gauge, Left, Metric, Role, Screen, Stepper, Words, screen
from trainer_app.riding.modes import Erg, Free, Resistance
from trainer_app.riding.power_match import Correction, Learning, Level
from trainer_app.riding.readings import Sample, Source
from trainer_app.riding.ride_control import RideControl, View
from trainer_app.riding.scaled_workout import ScaledWorkout
from trainer_app.workouts.workout import DEFAULT_RIDE, FreeRide, Ramp, Repeat, Steady, Watts, Workout

THRESHOLD = Workout(
    "4 x 4 threshold",
    (
        Ramp(600, Watts(125), Watts(188), label="Warmup"),
        Repeat(4, (Steady(240, Watts(262), label="Threshold"), Steady(180, Watts(138), label="Threshold"))),
        Ramp(300, Watts(162), Watts(112), label="Cooldown"),
        Steady(300, Watts(120)),
    ),
)
FREE = replace(RideControl(at=0, workout=FREE_RIDE).view(0), wanted=Free(), resistance_adjustable=False)
"""The default ride with nothing sending, on a trainer that has taken nothing on."""
TRAINER_ON: Mapping[Source, Status] = {Source.TRAINER: Connected("KICKR", "AA:00")}


def _say(view: View, statuses: Mapping[Source, Status] = TRAINER_ON) -> Screen:
    return screen(view, statuses)


def _at(elapsed_s: float, workout: Workout = THRESHOLD, intensity_percent: int = 100) -> View:
    """Riding in ERG at `elapsed_s`, with the clock running."""
    scaled = ScaledWorkout(workout, ftp=250)
    for _ in range(intensity_percent - 100):
        scaled = scaled.nudged(up=True)
    target_w = scaled.target_w(elapsed_s)
    wanted = Resistance(0) if target_w is None else Erg(target_w)
    return replace(
        FREE,
        wanted=wanted,
        elapsed_s=elapsed_s,
        stopped=False,
        pedalling_starts_it=False,
        target_w=target_w,
        workout=scaled.view(elapsed_s),
        power_adjustable=target_w is not None,
        resistance_adjustable=isinstance(wanted, Resistance),
    )


def _powered(view: View, shown_w: float, mean_w: float, in_target: bool = False) -> View:
    return replace(view, shown=Sample(power_w=shown_w), mean_power_w=mean_w, in_target=in_target)


# --- gauge


def test_in_target_the_gauge_is_green_and_says_so_with_the_needle_near_twelve_oclock() -> None:
    gauge = _say(_powered(_at(700), 271.4, 262, in_target=True)).gauge
    assert gauge == Gauge("271", "262", needle=0, words=Words("On target", Role.GOOD), trainer=None, match=None)


@pytest.mark.parametrize(
    ("mean_w", "needle", "words"),
    [
        (180, -0.25, "20 W under"),  # 10% off, and 40% off is the end of the arc
        (240, 0.5, "40 W over"),
        (280, 1, "80 W over"),
        (400, 1, "200 W over"),
        (60, -1, "140 W under"),
    ],
)
def test_off_target_the_needle_and_the_words_follow_the_mean_and_not_the_latest_reading(
    mean_w: float, needle: float, words: str
) -> None:
    gauge = _say(_powered(replace(FREE, wanted=Erg(200), target_w=200), 200, mean_w)).gauge
    assert (gauge.power, gauge.target, gauge.words) == ("200", "200", Words(words, Role.WARNING))
    assert gauge.needle == pytest.approx(needle)


def test_a_target_without_any_power_has_no_needle() -> None:
    gauge = _say(replace(FREE, wanted=Erg(200), target_w=200)).gauge
    assert (gauge.power, gauge.target, gauge.needle, gauge.words) == ("––", "200", None, Words("No power", Role.MUTED))


def test_a_target_of_0_w_has_the_needle_at_an_end_unless_met() -> None:
    zero = replace(FREE, wanted=Erg(0), target_w=0)
    assert _say(_powered(zero, 50, 50)).gauge.needle == 1
    assert _say(_powered(zero, 0, 0, in_target=True)).gauge.needle == 0


def test_without_a_target_the_gauge_says_the_resistance_or_free_ride() -> None:
    gauge = _say(_powered(replace(FREE, wanted=Resistance(40)), 150, 150)).gauge
    assert (gauge.power, gauge.target, gauge.needle, gauge.words) == ("150", None, None, Words("Resistance 40%"))
    assert _say(replace(FREE, wanted=Free())).gauge.words == Words("Free ride")


def test_in_resistance_mode_during_a_workout_the_gauge_works_against_the_workouts_target() -> None:
    gauge = _say(replace(_powered(_at(700), 250, 250), wanted=Resistance(40))).gauge
    assert (gauge.target, gauge.words) == ("262", Words("12 W under", Role.WARNING))


@pytest.mark.parametrize(
    ("match", "label", "value"),
    [
        (None, "Match", Words("Off")),
        (Learning(), "Match", Words("Learning…")),
        (Correction(-2.9, Level.OK), "Match", Words("-2.9%")),
        (Correction(12.0, Level.WARNING), "Match, far off", Words("+12.0%", Role.WARNING)),
        (Correction(-16.2, Level.ERROR), "Match, too far off", Words("-16.2%", Role.ERROR)),
    ],
)
def test_while_a_power_meter_is_sending_the_trainers_power_and_power_match_are_shown(
    match: Learning | Correction | None, label: str, value: Words
) -> None:
    gauge = _say(replace(FREE, show_trainer_power=True, trainer_power_w=270.2, match=match)).gauge
    assert (gauge.trainer, gauge.match) == (Metric("Trainer", Words("270"), "W"), Metric(label, value, ""))


# --- left and right


def test_during_a_workout_the_left_has_the_step_its_time_left_and_the_next_step() -> None:
    assert _say(_at(600 + 420 + 101)).left == Left("Threshold 2/4", Words("2:19"), "left", "3:00 at 138 W")


def test_the_time_left_is_in_the_warning_colour_in_a_steps_last_10_s() -> None:
    assert _say(_at(589)).left.clock == Words("0:11")
    assert _say(_at(590)).left.clock == Words("0:10", Role.WARNING)


@pytest.mark.parametrize(
    ("workout", "at", "title", "following"),
    [
        (THRESHOLD, 0, "Warmup", "4:00 at 262 W"),
        (THRESHOLD, 2200, "Threshold 4/4", "5:00 ramp 162–112 W"),
        (THRESHOLD, 2700, "Step 11 of 11", "5:00 free ride"),  # an Extension
        (Workout("W", (Steady(60, Watts(200)), FreeRide(3600))), 0, "Step 1 of 2", "1:00:00 free ride"),
        (Workout("W", (Repeat(2, (Steady(60, Watts(200)),)),)), 0, "1/2", "1:00 at 200 W"),
    ],
)
def test_the_next_step_is_told_by_its_length_and_target(workout: Workout, at: int, title: str, following: str) -> None:
    left = _say(_at(at, workout)).left
    assert (left.title, left.next) == (title, following)


def test_the_time_is_faded_while_the_clock_is_stopped_also_in_a_steps_last_10_s() -> None:
    assert _say(replace(_at(700), stopped=True)).left.clock.role is Role.MUTED
    assert _say(replace(_at(595), stopped=True)).left.clock.role is Role.MUTED


def test_the_default_ride_counts_down_from_30_minutes_and_then_goes_on_in_extensions_without_a_warning() -> None:
    assert _say(FREE).name == "Free ride"
    assert _say(FREE).left == Left("Free ride", Words("30:00", Role.MUTED), "left", "5:00 free ride")
    assert _say(_at(1795, DEFAULT_RIDE)).left.clock == Words("0:05")
    done = _say(_at(1801, DEFAULT_RIDE))
    assert done.left == Left("Workout done", Words("4:59"), "left in this extension", None)
    assert done.ridden == "30:01 ridden, workout 30:00"


def test_in_an_extension_the_left_says_workout_done_with_a_countdown_that_never_warns() -> None:
    assert _say(_at(2880 + 130)).left == Left("Workout done", Words("2:50"), "left in this extension", None)
    assert _say(_at(2880 + 295)).left.clock == Words("0:05")


def test_the_right_has_cadence_and_heart_rate() -> None:
    view = replace(FREE, shown=Sample(power_w=200, cadence_rpm=88.4, heart_rate_bpm=162))
    assert _say(view).right == (
        Metric("Cadence", Words("88"), "rpm"),
        Metric("Heart rate", Words("162"), "bpm"),
    )
    assert [metric.value.text for metric in _say(FREE).right] == ["––", "––"]


# --- top


def test_the_top_has_the_workouts_name_and_each_device_with_its_battery() -> None:
    said = _say(
        _at(0),
        {
            Source.TRAINER: Connected("KICKR CORE", "AA:00"),
            Source.HEART_RATE_STRAP: Retrying("Connection lost"),
            Source.POWER_METER: Connected("ASSIOMA", "CC:00", battery_percent=70),
        },
    )
    assert said.name == "4 x 4 threshold"
    assert said.devices == (
        DeviceLine(Role.GOOD, "Trainer", "KICKR CORE", ""),
        DeviceLine(Role.ERROR, "Heart rate, retrying", "Connection lost", ""),
        DeviceLine(Role.GOOD, "Power meter", "ASSIOMA", "70%"),
    )


def test_an_empty_battery_is_shown_and_one_not_reported_is_not() -> None:
    strap = Connected("Polar H10", "BB:00", battery_percent=0)
    meter = Connected("ASSIOMA", "CC:00", battery_percent=None)
    devices = _say(FREE, {Source.HEART_RATE_STRAP: strap, Source.POWER_METER: meter}).devices
    assert [device.battery for device in devices[1:]] == ["0%", ""]


def test_a_trainer_not_chosen_is_said_and_a_sensor_not_chosen_is_left_out() -> None:
    assert _say(FREE, {Source.HEART_RATE_STRAP: Looking()}).devices == (
        DeviceLine(Role.MUTED, "Trainer", "Not chosen", ""),
        DeviceLine(Role.WARNING, "Heart rate", "Looking…", ""),
    )


# --- above the strip


def test_above_the_strip_is_the_time_ridden() -> None:
    assert _say(_at(1161)).ridden == "19:21 of 48:00"
    assert _say(_at(2880 + 130)).ridden == "50:10 ridden, workout 48:00"
    assert _say(_at(754, DEFAULT_RIDE)).ridden == "12:34 of 30:00"


@pytest.mark.parametrize(
    ("elapsed_s", "stopped", "pedalling_starts_it", "words"),
    [
        (0, True, True, "Pedal to start"),
        (0, True, False, "Paused, press space"),
        (60, True, True, "Paused, pedal to resume"),
        (60, True, False, "Paused, press space"),
        (60, False, False, ""),
    ],
)
def test_a_stopped_clock_says_how_to_go_on(
    elapsed_s: float, stopped: bool, pedalling_starts_it: bool, words: str
) -> None:
    view = replace(FREE, elapsed_s=elapsed_s, stopped=stopped, pedalling_starts_it=pedalling_starts_it)
    assert _say(view).how_to_go_on == words


# --- buttons


def _filled(view: View) -> list[str]:
    return [button.label for button in _say(view).buttons if button.filled]


def test_each_button_has_its_key() -> None:
    assert _say(_at(700)).buttons == (
        Button(Action.PAUSE, "Pause", "space"),
        Button(Action.ERG, "ERG", "e", filled=True),
        Button(Action.RESISTANCE, "Resistance", "r"),
        Button(Action.POWER_MATCH, "Power match", "m"),
        Button(Action.FULL_SCREEN, "Full screen", "f"),
    )


def test_the_mode_in_use_and_a_paused_clock_are_filled_in() -> None:
    running = replace(FREE, stopped=False)
    assert _filled(running) == []
    assert _filled(replace(running, wanted=Resistance(40))) == ["Resistance"]
    assert _filled(replace(running, wanted=Erg(200), stopped=True)) == ["Resume", "ERG"]


def test_a_pair_of_minus_and_plus_is_there_only_when_it_has_something_to_change() -> None:
    intensity = Stepper(Action.LESS_POWER, Action.MORE_POWER, "←", "→", "Intensity", "102%")
    watts = Stepper(Action.LESS_POWER, Action.MORE_POWER, "←", "→", "ERG target", "200 W")
    resistance = Stepper(Action.LESS_RESISTANCE, Action.MORE_RESISTANCE, "↓", "↑", "Resistance", "40%")
    assert _say(FREE).steppers == ()
    assert _say(_at(700, intensity_percent=102)).steppers == (intensity,)
    guided = replace(_at(700, intensity_percent=102), wanted=Resistance(40), resistance_adjustable=True)
    assert _say(guided).steppers == (intensity, resistance)
    assert _say(replace(FREE, wanted=Erg(200), target_w=200, power_adjustable=True)).steppers == (watts,)
    own_watts = {"wanted": Erg(200), "target_w": 200, "power_adjustable": True, "resistance_adjustable": False}
    free_ride_step = _at(70, Workout("W", (Steady(60, Watts(250)), FreeRide(60))))
    assert _say(replace(free_ride_step, **own_watts)).steppers == (watts,)  # type: ignore[arg-type]
    extension = replace(_at(4000), wanted=Erg(200), target_w=200, power_adjustable=True, resistance_adjustable=False)
    assert _say(extension).steppers == (watts,)
