from trainer_app.riding.ride_clock import RideClock


def _ride(clock: RideClock, from_s: int, to_s: int, cadence_rpm: float | None = 90) -> None:
    """Records the cadence shown once a second, as the app does."""
    for at in range(from_s, to_s + 1):
        clock.record(at, cadence_rpm)


def _state(clock: RideClock, at: float) -> tuple[float, bool, bool]:
    return clock.elapsed_s(at), clock.stopped(at), clock.pedalling_starts_it(at)


STOPPED = True
PEDALLING_STARTS_IT = True


def test_the_clock_waits_for_the_first_pedal_stroke() -> None:
    clock = RideClock()
    _ride(clock, 0, 10, cadence_rpm=0)
    assert _state(clock, 10) == (0, STOPPED, PEDALLING_STARTS_IT)
    _ride(clock, 11, 80)
    assert _state(clock, 80) == (69, False, False)


def test_the_clock_stops_3_s_after_the_cadence_drops_under_20_rpm_and_goes_on_with_pedalling() -> None:
    clock = RideClock()
    _ride(clock, 0, 30)
    _ride(clock, 31, 40, cadence_rpm=19)
    _ride(clock, 41, 60, cadence_rpm=None)  # the trainer reports no cadence at all
    assert _state(clock, 60) == (33, STOPPED, PEDALLING_STARTS_IT)
    _ride(clock, 61, 70)
    assert _state(clock, 70) == (42, False, False)


def test_after_a_pause_the_clock_goes_on_once_the_rider_has_stopped_and_pedals_again() -> None:
    clock = RideClock()
    _ride(clock, 0, 10)
    clock.toggle(10)
    _ride(clock, 11, 20)  # still pedalling from before the pause
    assert _state(clock, 20) == (10, STOPPED, not PEDALLING_STARTS_IT)
    _ride(clock, 21, 22, cadence_rpm=0)
    assert _state(clock, 22) == (10, STOPPED, not PEDALLING_STARTS_IT)  # too short to be a stop
    _ride(clock, 23, 30, cadence_rpm=0)
    assert _state(clock, 30) == (10, STOPPED, PEDALLING_STARTS_IT)
    _ride(clock, 31, 41)
    assert _state(clock, 41) == (20, False, False)


def test_space_pauses_the_clock_while_pedalling_until_it_is_pressed_again() -> None:
    clock = RideClock()
    _ride(clock, 0, 10)
    clock.toggle(10.5)
    _ride(clock, 11, 30)
    assert _state(clock, 30) == (10.5, STOPPED, not PEDALLING_STARTS_IT)
    clock.toggle(30.5)
    _ride(clock, 31, 40)
    assert _state(clock, 40) == (20, False, False)


def test_space_resumes_a_clock_that_stopped_by_itself_and_it_stops_again_3_s_later_without_pedalling() -> None:
    clock = RideClock()
    _ride(clock, 0, 10)
    clock.toggle(20)  # nothing recorded since 10 s: stopped by itself at 13 s
    assert _state(clock, 22) == (15, False, False)
    _ride(clock, 23, 30, cadence_rpm=0)
    assert _state(clock, 30) == (16, STOPPED, PEDALLING_STARTS_IT)
