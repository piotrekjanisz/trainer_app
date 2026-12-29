import asyncio
import itertools
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fakes import Nearby, PowerMeterRecorder, Recorder, strap_ad, trainer_ad
from textual.pilot import Pilot
from textual.widgets import Digits, Label, OptionList, Sparkline
from textual.widgets._footer import FooterKey

from trainer_app import power_history, power_match, readings, remembered, rig, simulator, tui, workout_ride
from trainer_app.bluetooth import GattClient
from trainer_app.modes import Erg, Resistance
from trainer_app.readings import Source
from trainer_app.remembered import KnownDevice
from trainer_app.ride import Ride
from trainer_app.rig import Rig
from trainer_app.simulator import Demo, SimulatedPowerMeter
from trainer_app.tui import DevicePicker, RideApp
from trainer_app.workout import FreeRide, Steady, Watts, Workout

TICK_S = 0.05  # the ride ticks 20 times a second: power match learns, and workouts move on, quickly


async def _until(pilot: Pilot[None], condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not condition():
            await pilot.pause(0.01)


def _text(app: RideApp, selector: str) -> str:
    return str(app.query_one(selector, Label).render())


def _footer_arrows(app: RideApp) -> list[str]:
    """The arrow keys the ride's footer shows, also while the picker is open in front of it."""
    keys = [key.key for key in app.screen_stack[0].query(FooterKey)]
    return [key for key in keys if key in ("left", "right", "up", "down")]


async def test_left_and_right_change_the_power_and_up_and_down_the_resistance_each_shown_only_when_it_works() -> None:
    recorder = Recorder()
    app = RideApp(Ride(Rig.fixed({Source.TRAINER: recorder.connect})))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: len(app.query(FooterKey)) > 0)
        assert _footer_arrows(app) == []
        await pilot.press("e", "2", "0", "0", "enter")
        await _until(pilot, lambda: _footer_arrows(app) == ["left", "right"])
        await pilot.press("right", "right", "left", "up", "plus")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 205 W")
        await pilot.press("r", "5", "0", "enter")
        await _until(pilot, lambda: _footer_arrows(app) == ["up", "down"])
        await pilot.press("up", "up", "down", "right", "minus")
        await _until(pilot, lambda: _text(app, "#target") == "Target: resistance 51%")


async def test_letters_and_escape_in_the_entry_change_nothing() -> None:
    recorder = Recorder()
    app = RideApp(Ride(Rig.fixed({Source.TRAINER: recorder.connect})))
    async with app.run_test() as pilot:
        await pilot.press("e", "2", "q", "r", "escape")
        await pilot.pause()
        assert app.is_running
        assert _text(app, "#target") == "Target: free ride"
        await pilot.press("e", "enter")
        assert _text(app, "#target") == "Target: free ride"


async def test_device_pane_lists_the_trainer_only_while_connected() -> None:
    recorder = Recorder()
    app = RideApp(Ride(Rig.fixed({Source.TRAINER: recorder.connect})))
    async with app.run_test() as pilot:
        await _until(
            pilot,
            lambda: (
                _text(app, "DevicePane Label")
                == "● Trainer  Simulated trainer  00:00:00:00:00:00  ERG: 0-900 W, resistance: level 0-20"
            ),
        )
        recorder.drop()
        await _until(pilot, lambda: _text(app, "DevicePane Label") == "○ Trainer  Connection lost - retrying")


async def test_quit_disconnects() -> None:
    recorder = Recorder()
    app = RideApp(Ride(Rig.fixed({Source.TRAINER: recorder.connect})))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _text(app, "DevicePane Label").startswith("●"))
        await pilot.press("q")
        await _until(pilot, lambda: not app.is_running)
        assert recorder.closed == 1


async def test_shows_live_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.01)
    app = RideApp(Ride(Rig.fixed({Source.TRAINER: Demo().trainer})))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: app.query_one("#power Digits", Digits).value != "--")
        assert app.query_one("#heart-rate Digits", Digits).value != "--"
        await _until(pilot, lambda: list(app.query_one(Sparkline).data or [])[-1] > 0)
        await pilot.press("q")


def _digits(app: RideApp, metric: str) -> str:
    return app.query_one(f"#{metric} Digits", Digits).value


async def test_the_power_meter_drives_power_and_cadence_and_the_trainer_power_shows_beside_it_until_it_drops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)
    monkeypatch.setattr(readings, "STALE_AFTER_S", 0.2)
    monkeypatch.setattr(rig, "RETRY_DELAY_S", 1.0)
    power_meter = PowerMeterRecorder(power_w=231, cadence_rpm=70)
    app = RideApp(Ride(Rig.fixed({Source.TRAINER: Recorder().connect, Source.POWER_METER: power_meter.connect})))
    async with app.run_test() as pilot:
        assert not app.query_one("#trainer-power").display
        await _until(pilot, lambda: (_digits(app, "power"), _digits(app, "cadence")) == ("231", "70"))
        await _until(pilot, lambda: _digits(app, "trainer-power") != "--")
        assert app.query_one("#trainer-power").display
        assert "● Power meter  Simulated power meter  00:00:00:00:00:02  battery 70%" in _text(app, "DevicePane Label")
        power_meter.drop()
        await _until(pilot, lambda: _digits(app, "power") != "231")
        await _until(pilot, lambda: not app.query_one("#trainer-power").display)
        assert "--" not in (_digits(app, "power"), _digits(app, "cadence"))  # the trainer's
        assert _digits(app, "cadence") != "70"
        await pilot.press("q")  # stops the power meter before the screen goes


class BiasedPowerMeter:
    """Connects to a simulated power meter that reads a fixed share of the recorded trainer's power."""

    def __init__(self, recorder: Recorder, share: float) -> None:
        self.recorder = recorder
        self.share = share

    @asynccontextmanager
    async def connect(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        def __power() -> int:
            trainer = self.recorder.trainer
            return 0 if trainer is None else round(trainer.power_w * self.share)

        power_meter = SimulatedPowerMeter(power=__power, cadence_rpm=88)
        sending = asyncio.create_task(power_meter.ride())
        try:
            yield power_meter
        finally:
            sending.cancel()


def _fast_power_match(monkeypatch: pytest.MonkeyPatch) -> None:
    """Power match learning in under a second."""
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)
    monkeypatch.setattr(power_match, "SETTLE_S", 1.0)  # time for the trainer to ramp up to a new target
    monkeypatch.setattr(power_match, "FIRST_ESTIMATE_AFTER_S", 0.5)


def _matching_app(monkeypatch: pytest.MonkeyPatch, share: float) -> tuple[RideApp, Recorder]:
    """A trainer and a power meter reading `share` of its power, with power match learning in under a second."""
    _fast_power_match(monkeypatch)
    trainer = Recorder()
    power_meter = BiasedPowerMeter(trainer, share)
    rig = Rig.fixed({Source.TRAINER: trainer.connect, Source.POWER_METER: power_meter.connect})
    return RideApp(Ride(rig, tick_s=TICK_S)), trainer


def _power_targets(recorder: Recorder) -> list[int]:
    return [target.watts for target in recorder.received if isinstance(target, Erg)]


async def test_m_switches_power_match_off_and_on(monkeypatch: pytest.MonkeyPatch) -> None:
    app, trainer = _matching_app(monkeypatch, share=0.97)
    async with app.run_test() as pilot:
        await pilot.press("e", *"200", "enter")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 200 W · matched")
        await pilot.press("m")
        await _until(pilot, lambda: _power_targets(trainer)[-1] == 200)
        assert _text(app, "#target") == "Target: ERG 200 W"
        assert not app.query_one("#match").display
        await pilot.press("m")
        await _until(pilot, lambda: _power_targets(trainer)[-1] != 200)
        assert _text(app, "#target") == "Target: ERG 200 W · matched"
        assert app.query_one("#match").display
        assert 202 <= _power_targets(trainer)[-1] <= 210
        await pilot.press("q")


async def test_a_power_meter_far_off_the_trainer_shows_an_error_and_is_not_followed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, trainer = _matching_app(monkeypatch, share=1.5)
    async with app.run_test() as pilot:
        await pilot.press("e", *"200", "enter")
        await _until(pilot, lambda: _digits(app, "match").endswith("%!"))
        assert app.query_one("#match").has_class("error")
        assert _text(app, "#target") == "Target: ERG 200 W"
        assert set(_power_targets(trainer)) == {200}
        await pilot.press("q")


def _workout_app(monkeypatch: pytest.MonkeyPatch, workout: Workout) -> tuple[RideApp, Recorder]:
    """A trainer that sends data often, riding `workout` with the workout ticking 20 times a second."""
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)
    trainer = Recorder()
    return RideApp(Ride(Rig.fixed({Source.TRAINER: trainer.connect}), workout, tick_s=TICK_S)), trainer


async def test_space_pauses_the_workout_clock_and_the_trainer_keeps_its_target(monkeypatch: pytest.MonkeyPatch) -> None:
    app, trainer = _workout_app(monkeypatch, Workout("W", (Steady(30, Watts(200)), Steady(30, Watts(300)))))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _digits(app, "elapsed") == "0:01")
        await pilot.press("space")
        await _until(pilot, lambda: _text(app, "#workout-state") == "paused")
        paused_at = _digits(app, "elapsed")
        await pilot.pause(1.2)
        assert (_digits(app, "elapsed"), _power_targets(trainer)) == (paused_at, [200])
        await pilot.press("space")
        await _until(pilot, lambda: _text(app, "#workout-state") == "")
        await pilot.press("q")


def _resistance_targets(recorder: Recorder) -> list[float]:
    return [target.percent for target in recorder.received if isinstance(target, Resistance)]


async def test_r_keeps_the_workout_running_as_guidance_and_e_follows_it_in_erg_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, trainer = _workout_app(monkeypatch, Workout("W", (Steady(60, Watts(200)),)))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _digits(app, "elapsed") == "0:01")
        await pilot.press("r", *"40", "enter", "up")
        await _until(pilot, lambda: _text(app, "#target").endswith(" · resistance 41%"))
        assert _text(app, "#target").startswith("200 W")  # the workout keeps running, as guidance
        assert _digits(app, "interval-left").startswith("0:5")
        assert _resistance_targets(trainer) == [40, 41]
        assert _text(app, "#workout-state") == ""
        await pilot.press("e")
        assert not app.query_one(tui.TargetInput).display  # no watts to type
        await _until(pilot, lambda: _power_targets(trainer) == [200, 200])
        await pilot.press("right", "right")
        await _until(pilot, lambda: _power_targets(trainer)[-1] == 204)
        assert _text(app, "#workout-state") == "intensity 102%"
        await pilot.press("q")


async def test_target_w_turns_green_in_target_and_has_no_colour_in_a_free_ride_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(power_history, "MEAN_WINDOW_S", 0.3)
    app, _ = _workout_app(monkeypatch, Workout("W", (Steady(3, Watts(200)), FreeRide(30))))
    async with app.run_test() as pilot:
        assert not app.query_one("#workout-target").has_class("in-target")  # the trainer starts at 120 W
        await _until(pilot, lambda: app.query_one("#workout-target").has_class("in-target"))
        assert _digits(app, "workout-target") == "200"
        await _until(pilot, lambda: _digits(app, "workout-target") == "--")
        assert not app.query_one("#workout-target").has_class("in-target")
        await pilot.press("q")


async def test_the_workout_clocks_count_the_interval_down_and_the_workout_up_and_warn_of_the_next_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(workout_ride, "ENDING_SOON_S", 2)
    app, _ = _workout_app(monkeypatch, Workout("W", (Steady(4, Watts(200)), Steady(56, Watts(300)))))
    async with app.run_test() as pilot:
        assert str(app.query_one("#elapsed Label", Label).render()) == "ELAPSED OF 1:00"
        assert (_digits(app, "interval-left"), _digits(app, "elapsed")) == ("0:04", "0:00")
        assert not app.query_one("#interval-left").has_class("ending")
        await _until(pilot, lambda: _digits(app, "interval-left") == "0:02")
        assert app.query_one("#interval-left").has_class("ending")
        assert _digits(app, "elapsed") == "0:02"
        await _until(pilot, lambda: _digits(app, "interval-left") == "0:56")
        assert not app.query_one("#interval-left").has_class("ending")
        await pilot.press("q")


async def test_the_workout_clock_ticks_once_a_second_without_skipping_a_second() -> None:
    """At the app's own pace: a once-a-second redraw in step with the clock's seconds would skip and repeat them."""
    app = RideApp(Ride(Rig.fixed({Source.TRAINER: Recorder().connect}), Workout("W", (Steady(600, Watts(200)),))))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _digits(app, "elapsed") == "0:01")
        changes = [(time.monotonic(), "0:01")]
        while len(changes) < 6:
            await pilot.pause(0.005)
            if (shown := _digits(app, "elapsed")) != changes[-1][1]:
                changes.append((time.monotonic(), shown))
        assert [shown for _, shown in changes] == [f"0:0{second}" for second in range(1, 7)]
        assert all(0.85 < later - earlier < 1.15 for (earlier, _), (later, _) in itertools.pairwise(changes))
        await pilot.press("q")


async def test_the_workouts_clocks_give_way_to_workout_done_as_soon_as_it_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    trainer = Recorder()
    workout = Workout("W", (Steady(1, Watts(200)),))
    app = RideApp(Ride(Rig.fixed({Source.TRAINER: trainer.connect}), workout, tick_s=0.7))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _text(app, "#workout-state") == "")  # the clock starts on a tick
        monkeypatch.setattr(simulator, "DATA_PERIOD_S", 60)  # no more samples: nothing else repaints the ride
        started, shown = time.monotonic(), set[str]()
        while app.query_one("#workout-clocks").display:
            shown.add(_digits(app, "interval-left"))
            await pilot.pause(0.01)
        assert time.monotonic() - started < 1.25  # the next tick comes 1.4 s after the clock started
        assert _text(app, "#target").startswith("Workout done · ")
        assert shown == {"0:01"}
        await pilot.press("q")


async def test_without_a_workout_there_is_no_target_w_or_workout_clocks() -> None:
    app = RideApp(Ride(Rig.fixed({Source.TRAINER: Recorder().connect})))
    async with app.run_test():
        assert not app.query_one("#workout-target").display
        assert not app.query_one("#workout-clocks").display
        assert not app.query_one("#workout-state").display


async def test_a_trainer_without_erg_rides_the_workout_in_resistance_mode_saying_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)
    trainer = Recorder(erg=False)
    workout = Workout("W", (Steady(60, Watts(200)),))
    app = RideApp(Ride(Rig.fixed({Source.TRAINER: trainer.connect}), workout, tick_s=TICK_S))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _text(app, "#target").endswith(" · resistance 0%"))
        await _until(pilot, lambda: any("no ERG" in str(notice.message) for notice in app._notifications))
        await pilot.press("e", "up")
        await _until(pilot, lambda: _text(app, "#target").endswith(" · resistance 1%"))
        assert _power_targets(trainer) == []
        await pilot.press("q")


def _picker_lines(app: RideApp) -> list[str]:
    options = app.screen.query_one(OptionList)
    return [str(options.get_option_at_index(index).prompt) for index in range(options.option_count)]


def _ride_text(app: RideApp, selector: str) -> str:
    """Also while the picker is open in front of the ride."""
    return str(app.screen_stack[0].query_one(selector, Label).render())


async def test_without_a_remembered_trainer_the_picker_opens_and_the_trainer_picked_is_remembered_and_connected(
    tmp_path: Path,
) -> None:
    path = tmp_path / "devices.json"
    nearby = Nearby(
        (trainer_ad("AA:01", "SUITO 123"), Recorder().connect), (strap_ad("BB:01", "Polar H10"), Demo().strap)
    )
    app = RideApp(Ride(Rig.remembered(path, nearby.connect)), nearby.scan)
    async with app.run_test() as pilot:
        await _until(pilot, lambda: isinstance(app.screen, DevicePicker) and len(_picker_lines(app)) == 7)
        assert _picker_lines(app) == [
            "Trainer",
            "  SUITO 123  -60 dBm",
            "Heart rate",
            "  Polar H10  -55 dBm",
            "  None",
            "Power meter",
            "  None",
        ]
        await pilot.press("enter")
        assert remembered.load(path) == {Source.TRAINER: KnownDevice("AA:01", "SUITO 123")}
        await _until(pilot, lambda: _picker_lines(app)[1] == "  SUITO 123  in use")
        await pilot.press("escape")
        assert not isinstance(app.screen, DevicePicker)
        assert not nearby.scanning
        assert _text(app, "DevicePane Label").startswith("● Trainer  Simulated trainer")
        assert nearby.connected == [(Source.TRAINER, "AA:01")]


async def test_escape_on_the_first_picker_leaves_the_trainer_not_chosen_until_d_opens_the_picker_again(
    tmp_path: Path,
) -> None:
    nearby = Nearby((trainer_ad("AA:01", "SUITO 123"), Recorder().connect))
    app = RideApp(Ride(Rig.remembered(tmp_path / "devices.json", nearby.connect)), nearby.scan)
    async with app.run_test() as pilot:
        await _until(pilot, lambda: isinstance(app.screen, DevicePicker))
        await pilot.press("escape")
        assert app.is_running
        assert _text(app, "DevicePane Label") == "○ Trainer  not chosen, press d"
        assert not nearby.scanning
        await pilot.press("d")
        await _until(pilot, lambda: isinstance(app.screen, DevicePicker) and nearby.scanning)
    assert nearby.connected == []
    assert not (tmp_path / "devices.json").exists()


async def test_d_mid_ride_picks_another_trainer_which_takes_the_target_without_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {Source.TRAINER: KnownDevice("AA:01", "SUITO 123")})
    old, new = Recorder(), Recorder()
    nearby = Nearby((trainer_ad("AA:01", "SUITO 123"), old.connect), (trainer_ad("AA:02", "KICKR CORE"), new.connect))
    app = RideApp(Ride(Rig.remembered(path, nearby.connect)), nearby.scan)
    async with app.run_test() as pilot:
        await pilot.press("e", *"200", "enter")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 200 W")
        await pilot.press("d")
        await _until(pilot, lambda: isinstance(app.screen, DevicePicker) and len(_picker_lines(app)) == 7)
        assert _picker_lines(app)[:3] == ["Trainer", "  SUITO 123  in use", "  KICKR CORE  -60 dBm"]
        await pilot.press("e", "r")  # the ride's keys do nothing here
        assert not app.screen_stack[0].query_one(tui.TargetInput).display
        await pilot.press("down", "enter")
        await _until(pilot, lambda: new.received == [Erg(200)])
        assert remembered.load(path) == {Source.TRAINER: KnownDevice("AA:02", "KICKR CORE")}
        assert (old.opened, old.closed) == (1, 1)
        await _until(pilot, lambda: _picker_lines(app)[1] == "  KICKR CORE  in use")
        assert _ride_text(app, "#target") == "Target: ERG 200 W"


async def test_the_workout_clock_keeps_going_while_the_picker_is_open(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {Source.TRAINER: KnownDevice("AA:01", "SUITO 123")})
    nearby = Nearby((trainer_ad("AA:01", "SUITO 123"), Recorder().connect))
    workout = Workout("W", (Steady(600, Watts(200)),))
    app = RideApp(Ride(Rig.remembered(path, nearby.connect), workout), nearby.scan)
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _digits(app, "elapsed") == "0:01")
        await pilot.press("d")
        await _until(pilot, lambda: isinstance(app.screen, DevicePicker))
        elapsed = app.screen_stack[0].query_one("#elapsed").query_one(Digits)
        await _until(pilot, lambda: elapsed.value == "0:02")
        await pilot.press("q")


async def test_the_footers_keys_follow_the_workouts_steps_also_behind_the_picker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)
    path = tmp_path / "devices.json"
    remembered.save(path, {Source.TRAINER: KnownDevice("AA:01", "SUITO 123")})
    nearby = Nearby((trainer_ad("AA:01", "SUITO 123"), Recorder().connect))
    workout = Workout("W", (Steady(2, Watts(200)), FreeRide(2), Steady(60, Watts(200))))
    app = RideApp(Ride(Rig.remembered(path, nearby.connect), workout, tick_s=TICK_S), nearby.scan)
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _footer_arrows(app) == ["left", "right"])
        await _until(pilot, lambda: _footer_arrows(app) == ["left", "right", "up", "down"])
        await pilot.press("d")
        await _until(pilot, lambda: _ride_text(app, "#target").startswith("200 W"))
        await pilot.press("escape")
        await _until(pilot, lambda: _footer_arrows(app) == ["left", "right"])
        await pilot.press("q")


async def test_with_devices_given_up_front_there_is_no_picker() -> None:
    app = RideApp(Ride(Rig.fixed({Source.TRAINER: Demo().trainer})))
    async with app.run_test() as pilot:
        await pilot.press("d")
        await pilot.pause()
        assert not isinstance(app.screen, DevicePicker)
        assert "d" not in app.screen.active_bindings  # nor shown in the footer
