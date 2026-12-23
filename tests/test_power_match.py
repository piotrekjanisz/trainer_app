import pytest

from trainer_app.modes import Erg, Resistance
from trainer_app.power_match import Correction, Learning, Level, PowerMatch
from trainer_app.readings import Sample


def _ride(
    match: PowerMatch,
    from_s: int,
    to_s: int,
    wanted: Erg,
    trainer_w: float,
    meter_w: float | None,
    cadence_rpm: float = 90,
) -> list[int]:
    """Rides one second at a time, as the app does: records both sources, then asks for the trainer's target."""
    targets = []
    for at in range(from_s, to_s + 1):
        meter = Sample() if meter_w is None else Sample(power_w=meter_w, cadence_rpm=cadence_rpm)
        match.record(at, wanted, Sample(power_w=trainer_w, cadence_rpm=cadence_rpm), meter)
        targets.append(match.target(wanted, at))
    return targets


def test_holds_the_wanted_watts_until_60_s_of_usable_riding_then_applies_the_first_ratio() -> None:
    match = PowerMatch()
    targets = _ride(match, 0, 71, Erg(200), trainer_w=200, meter_w=210)
    # Usable from 10 s after the target was set, so the first ratio (210 / 200) comes at 70 s.
    assert targets[69] == 200
    assert targets[71] == 190


def test_follows_drift_once_the_old_riding_is_out_of_the_3_minute_window() -> None:
    match = PowerMatch()
    _ride(match, 0, 299, Erg(200), trainer_w=200, meter_w=210)
    targets = _ride(match, 300, 899, Erg(200), trainer_w=200, meter_w=200)
    assert targets[-1] in (199, 200)  # within the 2 W step


def test_follows_drift_in_steps_of_at_most_1_percent_at_least_30_s_apart() -> None:
    match = PowerMatch()
    _ride(match, 0, 299, Erg(200), trainer_w=200, meter_w=210)  # matched at 190 W
    targets = _ride(match, 300, 1199, Erg(200), trainer_w=200, meter_w=220)  # now 10% apart: 182 W wanted
    changes = [
        (at, target) for at, (before, target) in enumerate(zip([190, *targets], targets), 300) if target != before
    ]
    assert len(changes) > 1
    for (at, target), (next_at, next_target) in zip([(270, 190), *changes], changes):
        assert next_at - at >= 30
        assert abs(next_target - target) <= target / 100
    assert targets[-1] in (182, 183)  # within the 2 W step of 200 / 1.10


def test_riding_below_40_rpm_teaches_nothing() -> None:
    match = PowerMatch()
    assert _ride(match, 0, 119, Erg(200), trainer_w=200, meter_w=210, cadence_rpm=39)[-1] == 200
    assert _ride(match, 120, 199, Erg(200), trainer_w=200, meter_w=210, cadence_rpm=40)[-1] == 190


def test_switched_off_it_sends_the_wanted_watts_but_keeps_learning_for_when_it_is_back_on() -> None:
    match = PowerMatch()
    _ride(match, 0, 99, Erg(200), trainer_w=200, meter_w=210)
    match.toggle()
    assert set(_ride(match, 100, 499, Erg(200), trainer_w=200, meter_w=220)) == {200}
    match.toggle()
    assert match.target(Erg(200), at=500) == 182  # 200 / 1.10 straight away


def test_the_match_reading_shows_learning_then_the_correction_and_nothing_while_switched_off() -> None:
    match = PowerMatch()
    _ride(match, 0, 50, Erg(200), trainer_w=200, meter_w=210)
    assert match.reading() == Learning()
    _ride(match, 51, 80, Erg(200), trainer_w=200, meter_w=210)
    assert match.reading() == Correction(5.0, Level.OK)
    match.toggle()
    assert match.reading() is None


def test_a_drift_of_10_percent_or_more_is_a_warning() -> None:
    match = PowerMatch()
    _ride(match, 0, 99, Erg(200), trainer_w=200, meter_w=219)
    assert match.reading() == Correction(9.5, Level.OK)
    _ride(match, 100, 399, Erg(200), trainer_w=200, meter_w=180)
    assert match.reading() == Correction(-10.0, Level.WARNING)


def test_beyond_15_percent_it_stops_following_until_the_power_meter_is_back_inside_the_limit() -> None:
    match = PowerMatch()
    _ride(match, 0, 99, Erg(200), trainer_w=200, meter_w=210)  # matched at 190 W
    failing = _ride(match, 100, 699, Erg(200), trainer_w=200, meter_w=300)
    assert match.reading() == Correction(50.0, Level.ERROR)
    assert min(failing) >= 174  # 200 / 1.15
    assert len(set(failing[-300:])) == 1
    recovered = _ride(match, 700, 1299, Erg(200), trainer_w=200, meter_w=210)
    assert match.reading() == Correction(5.0, Level.OK)
    assert abs(recovered[-1] - 190) < 2


def test_while_the_power_meter_is_away_it_keeps_the_corrected_target_but_is_not_matched() -> None:
    match = PowerMatch()
    assert not match.matched  # still learning
    _ride(match, 0, 99, Erg(200), trainer_w=200, meter_w=210)
    assert match.matched
    assert set(_ride(match, 100, 399, Erg(200), trainer_w=200, meter_w=None)) == {190}
    assert not match.matched
    _ride(match, 400, 401, Erg(200), trainer_w=200, meter_w=210)
    assert match.matched


def test_the_ratio_carries_over_to_a_new_wanted_watts() -> None:
    match = PowerMatch()
    _ride(match, 0, 99, Erg(200), trainer_w=200, meter_w=210)
    assert match.target(Erg(300), at=100) == 286  # 300 / 1.05


def test_riding_within_10_s_of_a_target_change_teaches_nothing() -> None:
    match = PowerMatch()
    for start in range(0, 200, 9):  # the rider changes the target every 9 s
        _ride(match, start, start + 8, Erg(200 + start % 2), trainer_w=200, meter_w=210)
    assert match.reading() == Learning()


def test_a_power_meter_dropout_holds_the_target_even_while_it_was_still_stepping_toward_a_new_ratio() -> None:
    match = PowerMatch()
    _ride(match, 0, 299, Erg(200), trainer_w=200, meter_w=210)  # matched at 190 W
    stepping = _ride(match, 300, 499, Erg(200), trainer_w=200, meter_w=228)  # on its way to 200 / 1.14 = 175 W
    assert stepping[-1] > 176
    assert set(_ride(match, 500, 799, Erg(200), trainer_w=200, meter_w=None)) == {stepping[-1]}


@pytest.mark.parametrize(
    "away",
    [
        (Resistance(40), Sample(power_w=200, cadence_rpm=90)),  # the rider switched to resistance and back
        (Erg(200), Sample()),  # the trainer dropped and reconnected
    ],
)
def test_coming_back_to_erg_at_the_same_watts_waits_10_s_before_learning(away: tuple[Erg | Resistance, Sample]) -> None:
    match = PowerMatch()
    _ride(match, 0, 40, Erg(200), trainer_w=200, meter_w=210)  # 30 s usable, from 10 s on
    mode, trainer = away
    for at in range(41, 61):
        match.record(at, mode, trainer, Sample(power_w=210, cadence_rpm=90))
    _ride(match, 61, 95, Erg(200), trainer_w=200, meter_w=210)
    assert match.reading() == Learning()  # 30 more usable seconds only come at 101 s
    _ride(match, 96, 105, Erg(200), trainer_w=200, meter_w=210)
    assert match.reading() == Correction(5.0, Level.OK)


def test_the_match_reading_shows_nothing_while_the_power_meter_is_away() -> None:
    match = PowerMatch()
    _ride(match, 0, 99, Erg(200), trainer_w=200, meter_w=210)
    _ride(match, 100, 101, Erg(200), trainer_w=200, meter_w=None)
    assert match.reading() is None
