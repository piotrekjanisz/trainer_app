import asyncio
import itertools
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import Digits, Label, OptionList, Sparkline

from trainer_app import cps, ftms, hrs, power_match, readings, remembered, simulator, tui, workout_ride
from trainer_app.bluetooth import Connector, DeviceNotFound, GattClient
from trainer_app.picker import Advertisement
from trainer_app.readings import Source
from trainer_app.remembered import KnownDevice
from trainer_app.simulator import Demo, SimulatedPowerMeter, SimulatedStrap, SimulatedTrainer
from trainer_app.tui import Choosing, DevicePicker, RideApp
from trainer_app.workout import FreeRide, Steady, Watts, Workout


class Recorder:
    """Connects to simulated trainers that send data, recording control writes and how connections end."""

    def __init__(self, rejected: ftms.OpCode | None = None, erg: bool = True) -> None:
        self.rejected = rejected
        self.erg = erg
        self.written: list[str] = []
        self.opened = 0
        self.closed = 0
        self.drop: Callable[[], None] = lambda: None
        self.trainer: SimulatedTrainer | None = None

    @asynccontextmanager
    async def connect(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        recorder = self

        class __Trainer(SimulatedTrainer):
            async def read_gatt_char(self, char_specifier: str) -> bytearray:
                if char_specifier == ftms.FEATURE and not recorder.erg:
                    return bytearray((0).to_bytes(4, "little") + (1 << 2).to_bytes(4, "little"))  # resistance only
                return await super().read_gatt_char(char_specifier)

            async def write_gatt_char(self, char_specifier: str, data: bytes, response: bool) -> None:
                recorder.written.append(data.hex())
                if data[0] == recorder.rejected:
                    self._notify(ftms.CONTROL_POINT, bytes([ftms.OpCode.RESPONSE, data[0], ftms.ResultCode.FAILED]))
                else:
                    await super().write_gatt_char(char_specifier, data, response)

        self.opened += 1
        self.drop = on_disconnect
        trainer = self.trainer = __Trainer()
        riding = asyncio.create_task(trainer.ride())
        try:
            yield trainer
        finally:
            riding.cancel()
            self.closed += 1


async def _until(pilot: Pilot[None], condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not condition():
            await pilot.pause(0.01)


def _text(app: RideApp, selector: str) -> str:
    return str(app.query_one(selector, Label).render())


async def test_typing_a_target_then_nudging() -> None:
    recorder = Recorder()
    app = RideApp({Source.TRAINER: recorder.connect})
    async with app.run_test() as pilot:
        await pilot.press("e", "2", "0", "0", "enter")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 200 W")
        await pilot.press("up")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 205 W")
        await pilot.press("r", "5", "0", "enter")
        await _until(pilot, lambda: _text(app, "#target") == "Target: resistance 50%")
        await pilot.press("up")
        await _until(pilot, lambda: _text(app, "#target") == "Target: resistance 51%")
    assert recorder.written == ["00", "07", "05c800", "05cd00", "046400", "046600"]


async def test_target_is_clamped_to_the_trainer_range() -> None:
    app = RideApp({Source.TRAINER: Recorder().connect})
    async with app.run_test() as pilot:
        await pilot.press("e", *"9999", "enter")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 900 W")


async def test_letters_and_escape_in_the_entry_change_nothing() -> None:
    recorder = Recorder()
    app = RideApp({Source.TRAINER: recorder.connect})
    async with app.run_test() as pilot:
        await pilot.press("e", "2", "q", "r", "escape")
        await pilot.pause()
        assert app.is_running
        assert _text(app, "#target") == "Target: free ride"
        await pilot.press("e", "enter")
        assert _text(app, "#target") == "Target: free ride"


async def test_rejected_target_falls_back_to_the_last_accepted_one() -> None:
    app = RideApp({Source.TRAINER: Recorder(rejected=ftms.OpCode.SET_TARGET_RESISTANCE).connect})
    async with app.run_test() as pilot:
        await pilot.press("e", *"150", "enter")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 150 W")
        await pilot.press("r", *"40", "enter")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 150 W")


async def test_reconnects_and_restores_the_target(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tui, "RETRY_DELAY_S", 0.01)
    recorder = Recorder()
    app = RideApp({Source.TRAINER: recorder.connect})
    async with app.run_test() as pilot:
        await pilot.press("e", *"200", "enter")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 200 W")
        recorder.written.clear()
        recorder.drop()
        await _until(pilot, lambda: recorder.written == ["00", "07", "05c800"])
        assert (recorder.opened, recorder.closed) == (2, 1)


async def test_device_pane_lists_the_trainer_only_while_connected() -> None:
    recorder = Recorder()
    app = RideApp({Source.TRAINER: recorder.connect})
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
    app = RideApp({Source.TRAINER: recorder.connect})
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _text(app, "DevicePane Label").startswith("●"))
        await pilot.press("q")
        await _until(pilot, lambda: not app.is_running)
        assert recorder.closed == 1


async def test_shows_live_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.01)
    app = RideApp({Source.TRAINER: Demo().trainer})
    async with app.run_test() as pilot:
        await _until(pilot, lambda: app.query_one("#power Digits", Digits).value != "--")
        assert app.query_one("#heart-rate Digits", Digits).value != "--"
        await pilot.press("q")


class StrapRecorder:
    """Connects to simulated straps that send all the time, and can drop the current one."""

    def __init__(self, heart_rate: int) -> None:
        self.heart_rate = heart_rate
        self.drop: Callable[[], None] = lambda: None

    @asynccontextmanager
    async def connect(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        self.drop = on_disconnect
        strap = SimulatedStrap(heart_rate=lambda: self.heart_rate)
        sending = asyncio.create_task(strap.ride())
        try:
            yield strap
        finally:
            sending.cancel()


async def test_a_dropped_strap_falls_back_to_the_trainer_heart_rate_and_leaves_the_target_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)
    monkeypatch.setattr(readings, "STALE_AFTER_S", 0.2)
    monkeypatch.setattr(tui, "RETRY_DELAY_S", 1.0)
    trainer = Recorder()
    strap = StrapRecorder(heart_rate=151)
    app = RideApp({Source.TRAINER: trainer.connect, Source.HEART_RATE_STRAP: strap.connect})
    async with app.run_test() as pilot:
        await pilot.press("e", *"200", "enter")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 200 W")
        await _until(pilot, lambda: app.query_one("#heart-rate Digits", Digits).value == "151")
        assert "● Heart rate  Simulated strap  00:00:00:00:00:01  battery 85%" in _text(app, "DevicePane Label")
        trainer.written.clear()
        strap.drop()
        await _until(pilot, lambda: app.query_one("#heart-rate Digits", Digits).value != "151")
        assert app.query_one("#heart-rate Digits", Digits).value != "--"  # the trainer's
        assert "○ Heart rate  Connection lost - retrying" in _text(app, "DevicePane Label")
        assert (_text(app, "#target"), trainer.written, trainer.opened) == ("Target: ERG 200 W", [], 1)


class PowerMeterRecorder:
    """Connects to simulated power meters that send all the time, and can drop the current one."""

    def __init__(self, power_w: int, cadence_rpm: float) -> None:
        self.power_w = power_w
        self.cadence_rpm = cadence_rpm
        self.drop: Callable[[], None] = lambda: None

    @asynccontextmanager
    async def connect(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        self.drop = on_disconnect
        power_meter = SimulatedPowerMeter(power=lambda: self.power_w, cadence_rpm=self.cadence_rpm)
        sending = asyncio.create_task(power_meter.ride())
        try:
            yield power_meter
        finally:
            sending.cancel()


def _digits(app: RideApp, metric: str) -> str:
    return app.query_one(f"#{metric} Digits", Digits).value


async def test_the_power_meter_drives_power_and_cadence_and_the_trainer_power_shows_beside_it_until_it_drops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)
    monkeypatch.setattr(readings, "STALE_AFTER_S", 0.2)
    monkeypatch.setattr(tui, "RETRY_DELAY_S", 1.0)
    power_meter = PowerMeterRecorder(power_w=231, cadence_rpm=70)
    app = RideApp({Source.TRAINER: Recorder().connect, Source.POWER_METER: power_meter.connect})
    async with app.run_test() as pilot:
        assert not app.query_one("#trainer-power").display
        await _until(pilot, lambda: (_digits(app, "power"), _digits(app, "cadence")) == ("231", "70"))
        await _until(pilot, lambda: _digits(app, "trainer-power") != "--")
        assert app.query_one("#trainer-power").display
        assert "● Power  Simulated power meter  00:00:00:00:00:02  battery 70%" in _text(app, "DevicePane Label")
        power_meter.drop()
        await _until(pilot, lambda: _digits(app, "power") != "231")
        await _until(pilot, lambda: not app.query_one("#trainer-power").display)
        assert "--" not in (_digits(app, "power"), _digits(app, "cadence"))  # the trainer's
        assert _digits(app, "cadence") != "70"
        await pilot.press("q")  # stops the power meter before the screen goes


async def test_the_power_graph_follows_the_power_meter_while_the_trainer_is_away(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)
    monkeypatch.setattr(tui, "RETRY_DELAY_S", 60.0)
    trainer = Recorder()
    power_meter = PowerMeterRecorder(power_w=231, cadence_rpm=70)
    app = RideApp({Source.TRAINER: trainer.connect, Source.POWER_METER: power_meter.connect})
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _digits(app, "power") == "231")
        trainer.drop()
        await _until(pilot, lambda: "○ Trainer" in _text(app, "DevicePane Label"))
        power_meter.power_w = 245
        await _until(pilot, lambda: list(app.query_one(Sparkline).data or [])[-1] == 245)
        await pilot.press("q")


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
    monkeypatch.setattr(tui, "MATCH_PERIOD_S", 0.05)
    monkeypatch.setattr(power_match, "SETTLE_S", 1.0)  # time for the trainer to ramp up to a new target
    monkeypatch.setattr(power_match, "FIRST_ESTIMATE_AFTER_S", 0.5)


def _matching_app(monkeypatch: pytest.MonkeyPatch, share: float) -> tuple[RideApp, Recorder]:
    """A trainer and a power meter reading `share` of its power, with power match learning in under a second."""
    _fast_power_match(monkeypatch)
    trainer = Recorder()
    power_meter = BiasedPowerMeter(trainer, share)
    return RideApp({Source.TRAINER: trainer.connect, Source.POWER_METER: power_meter.connect}), trainer


def _power_targets(recorder: Recorder) -> list[int]:
    return [int.from_bytes(bytes.fromhex(write)[1:], "little") for write in recorder.written if write.startswith("05")]


async def test_with_a_power_meter_erg_holds_the_wanted_watts_as_the_power_meter_reads_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, trainer = _matching_app(monkeypatch, share=0.97)
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _digits(app, "match") == "…")
        await pilot.press("e", *"200", "enter")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 200 W · matched")
        assert -4 <= float(_digits(app, "match").rstrip("%")) <= -2  # the trainer reports power with noise
        await _until(pilot, lambda: _power_targets(trainer)[-1] != 200)
        assert _power_targets(trainer)[0] == 200
        assert 202 <= _power_targets(trainer)[-1] <= 210  # 200 / 0.97 = 206, give or take the trainer's noise
        await pilot.press("q")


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


async def test_a_corrected_target_beyond_the_trainer_range_shows_the_watts_the_power_meter_will_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, trainer = _matching_app(monkeypatch, share=0.95)
    async with app.run_test() as pilot:
        await pilot.press("e", *"880", "enter")  # 880 / 0.95 = 926 W, beyond the trainer's 900 W
        await _until(pilot, lambda: _power_targets(trainer)[-1] == 900)
        await _until(pilot, lambda: _text(app, "#target").endswith("· matched"))
        await pilot.pause(0.3)  # time for a second, wrong write to show up
        wanted_w = int(_text(app, "#target").split()[2])
        assert 845 <= wanted_w <= 865  # 900 W at the trainer reads about 855 W on the power meter
        assert _power_targets(trainer)[-1] >= 899  # rounding the wanted watts may cost the trainer 1 W, no more
        await pilot.press("q")


def _workout_app(monkeypatch: pytest.MonkeyPatch, workout: Workout) -> tuple[RideApp, Recorder]:
    """A trainer that sends data often, riding `workout` with the workout ticking 20 times a second."""
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)
    monkeypatch.setattr(tui, "MATCH_PERIOD_S", 0.05)
    trainer = Recorder()
    return RideApp({Source.TRAINER: trainer.connect}, workout), trainer


async def test_a_workout_in_watts_steps_the_trainer_through_its_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    app, trainer = _workout_app(monkeypatch, Workout("W", (Steady(1, Watts(150)), Steady(1, Watts(250)))))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _text(app, "#target") == "Workout done")
        assert _power_targets(trainer) == [150, 250]
        await pilot.press("q")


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


def _resistance_targets(recorder: Recorder) -> list[int]:
    """In tenths of a level; the simulated trainer has 200, so 1% is 2 tenths."""
    return [int.from_bytes(bytes.fromhex(write)[1:], "little") for write in recorder.written if write.startswith("04")]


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
        assert _resistance_targets(trainer) == [80, 82]
        assert _text(app, "#workout-state") == ""
        await pilot.press("e")
        assert not app.query_one(tui.TargetInput).display  # no watts to type
        await _until(pilot, lambda: _power_targets(trainer) == [200, 200])
        await pilot.press("up", "up")
        await _until(pilot, lambda: _power_targets(trainer)[-1] == 204)
        assert _text(app, "#workout-state") == "intensity 102%"
        await pilot.press("q")


async def test_target_w_turns_green_in_target_and_has_no_colour_in_a_free_ride_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(workout_ride, "IN_TARGET_WINDOW_S", 0.3)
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
    app = RideApp({Source.TRAINER: Recorder().connect}, Workout("W", (Steady(600, Watts(200)),)))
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


async def test_without_a_workout_there_is_no_target_w_or_workout_clocks() -> None:
    app = RideApp({Source.TRAINER: Recorder().connect})
    async with app.run_test():
        assert not app.query_one("#workout-target").display
        assert not app.query_one("#workout-clocks").display
        assert not app.query_one("#workout-state").display


async def test_a_trainer_without_erg_rides_the_workout_in_resistance_mode_saying_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)
    monkeypatch.setattr(tui, "MATCH_PERIOD_S", 0.05)
    trainer = Recorder(erg=False)
    app = RideApp({Source.TRAINER: trainer.connect}, Workout("W", (Steady(60, Watts(200)),)))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _text(app, "#target").endswith(" · resistance 0%"))
        assert any("no ERG" in str(notice.message) for notice in app._notifications)
        await pilot.press("e", "up")
        await _until(pilot, lambda: _text(app, "#target").endswith(" · resistance 1%"))
        assert _power_targets(trainer) == []
        await pilot.press("q")


async def test_a_trainer_without_erg_rides_a_workout_that_starts_with_a_free_ride_step_in_resistance_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)
    monkeypatch.setattr(tui, "MATCH_PERIOD_S", 0.05)
    trainer = Recorder(erg=False)
    app = RideApp({Source.TRAINER: trainer.connect}, Workout("W", (FreeRide(1), Steady(60, Watts(200)))))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _text(app, "#target").startswith("200 W"))
        await pilot.pause(0.3)  # time for rejected power targets to show up
        assert [notice.severity for notice in app._notifications] == ["warning"]  # the notice, no rejected target
        await pilot.press("up")
        await _until(pilot, lambda: _text(app, "#target").endswith(" · resistance 1%"))
        assert [notice.severity for notice in app._notifications] == ["warning"]
        assert _power_targets(trainer) == []
        await pilot.press("q")


class Nearby:
    """Bluetooth for the device picker: devices around to scan for and connect to by address."""

    def __init__(self, *devices: tuple[Advertisement, Connector]) -> None:
        self._devices = devices
        self.scanning = False
        self.connected: list[tuple[Source, str]] = []

    @asynccontextmanager
    async def scan(self, seen: Callable[[Advertisement], None]) -> AsyncIterator[None]:
        self.scanning = True
        try:
            for advertisement, _ in self._devices:
                seen(advertisement)
            yield
        finally:
            self.scanning = False

    def connect(self, source: Source, address: str) -> Connector:
        @asynccontextmanager
        async def __connect(on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
            self.connected.append((source, address))
            for advertisement, connector in self._devices:
                if advertisement.address == address:
                    async with connector(on_disconnect) as client:
                        yield client
                    return
            raise DeviceNotFound(f"{address} is not around")

        return __connect


def _trainer_ad(address: str, name: str) -> Advertisement:
    return Advertisement(address, name, -60, frozenset({ftms.FTMS_SERVICE}))


def _strap_ad(address: str, name: str) -> Advertisement:
    return Advertisement(address, name, -55, frozenset({hrs.HEART_RATE_SERVICE}))


def _meter_ad(address: str, name: str) -> Advertisement:
    return Advertisement(address, name, -65, frozenset({cps.CYCLING_POWER_SERVICE}))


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
        (_trainer_ad("AA:01", "SUITO 123"), Recorder().connect), (_strap_ad("BB:01", "Polar H10"), Demo().strap)
    )
    app = RideApp(Choosing(path, nearby.connect, nearby.scan))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: isinstance(app.screen, DevicePicker) and len(_picker_lines(app)) == 7)
        assert _picker_lines(app) == [
            "Trainer",
            "  SUITO 123  -60 dBm",
            "Heart rate",
            "  Polar H10  -55 dBm",
            "  None",
            "Power",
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
    nearby = Nearby((_trainer_ad("AA:01", "SUITO 123"), Recorder().connect))
    app = RideApp(Choosing(tmp_path / "devices.json", nearby.connect, nearby.scan))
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


async def test_remembered_devices_are_connected_by_address_and_one_not_around_is_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tui, "RETRY_DELAY_S", 0.01)
    path = tmp_path / "devices.json"
    remembered.save(
        path, {Source.TRAINER: KnownDevice("AA:01", "SUITO 123"), Source.HEART_RATE_STRAP: KnownDevice("BB:09", "Old")}
    )
    nearby = Nearby(
        (_trainer_ad("AA:02", "KICKR CORE"), Recorder().connect),
        (_trainer_ad("AA:01", "SUITO 123"), Recorder().connect),
        (_strap_ad("BB:01", "Polar H10"), Demo().strap),
    )
    app = RideApp(Choosing(path, nearby.connect, nearby.scan))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: nearby.connected.count((Source.HEART_RATE_STRAP, "BB:09")) >= 2)
        assert not isinstance(app.screen, DevicePicker)
        assert not nearby.scanning
        assert nearby.connected.count((Source.TRAINER, "AA:01")) == 1
        assert {address for _, address in nearby.connected} == {"AA:01", "BB:09"}
        assert _text(app, "DevicePane Label").startswith("● Trainer  Simulated trainer")


async def test_d_mid_ride_picks_another_trainer_which_takes_the_target_without_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {Source.TRAINER: KnownDevice("AA:01", "SUITO 123")})
    old, new = Recorder(), Recorder()
    nearby = Nearby((_trainer_ad("AA:01", "SUITO 123"), old.connect), (_trainer_ad("AA:02", "KICKR CORE"), new.connect))
    app = RideApp(Choosing(path, nearby.connect, nearby.scan))
    async with app.run_test() as pilot:
        await pilot.press("e", *"200", "enter")
        await _until(pilot, lambda: _text(app, "#target") == "Target: ERG 200 W")
        await pilot.press("d")
        await _until(pilot, lambda: isinstance(app.screen, DevicePicker) and len(_picker_lines(app)) == 7)
        assert _picker_lines(app)[:3] == ["Trainer", "  SUITO 123  in use", "  KICKR CORE  -60 dBm"]
        await pilot.press("e", "r")  # the ride's keys do nothing here
        assert not app.screen_stack[0].query_one(tui.TargetInput).display
        await pilot.press("down", "enter")
        await _until(pilot, lambda: new.written == ["00", "07", "05c800"])
        assert remembered.load(path) == {Source.TRAINER: KnownDevice("AA:02", "KICKR CORE")}
        assert (old.opened, old.closed) == (1, 1)
        await _until(pilot, lambda: _picker_lines(app)[1] == "  KICKR CORE  in use")
        assert _ride_text(app, "#target") == "Target: ERG 200 W"


async def test_none_disconnects_a_sensor_and_forgets_it(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    trainer = KnownDevice("AA:01", "SUITO 123")
    remembered.save(path, {Source.TRAINER: trainer, Source.HEART_RATE_STRAP: KnownDevice("BB:01", "Polar H10")})
    nearby = Nearby(
        (_trainer_ad("AA:01", "SUITO 123"), Recorder().connect), (_strap_ad("BB:01", "Polar H10"), Demo().strap)
    )
    app = RideApp(Choosing(path, nearby.connect, nearby.scan))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: "● Heart rate  Simulated strap" in _text(app, "DevicePane Label"))
        await pilot.press("d")
        await _until(
            pilot, lambda: isinstance(app.screen, DevicePicker) and "  Polar H10  in use" in _picker_lines(app)
        )
        await pilot.press("down", "down", "enter")  # past the strap to its None
        await _until(pilot, lambda: "Heart rate" not in _ride_text(app, "DevicePane Label"))
        assert remembered.load(path) == {Source.TRAINER: trainer}
        assert _picker_lines(app)[2:4] == ["Heart rate", "  Polar H10  -55 dBm"]


async def test_another_power_meter_starts_power_match_afresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fast_power_match(monkeypatch)
    trainer = Recorder()
    path = tmp_path / "devices.json"
    remembered.save(
        path, {Source.TRAINER: KnownDevice("AA:01", "SUITO 123"), Source.POWER_METER: KnownDevice("CC:01", "Low")}
    )
    nearby = Nearby(
        (_trainer_ad("AA:01", "SUITO 123"), trainer.connect),
        (_meter_ad("CC:01", "Low"), BiasedPowerMeter(trainer, 0.9).connect),
        (_meter_ad("CC:02", "True"), BiasedPowerMeter(trainer, 1.0).connect),
    )
    app = RideApp(Choosing(path, nearby.connect, nearby.scan))
    async with app.run_test() as pilot:
        await pilot.press("e", *"200", "enter")
        await _until(pilot, lambda: _power_targets(trainer)[-1] > 215)  # 200 / 0.9 = 222
        await pilot.press("d")
        await _until(pilot, lambda: isinstance(app.screen, DevicePicker) and "  True  -65 dBm" in _picker_lines(app))
        before = len(_power_targets(trainer))
        await pilot.press("down", "down", "down", "enter")  # past the strap's None and the meter in use
        await _until(pilot, lambda: 200 in _power_targets(trainer)[before:])  # then learning afresh
        await pilot.press("q")


async def test_the_workout_clock_keeps_going_while_the_picker_is_open(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {Source.TRAINER: KnownDevice("AA:01", "SUITO 123")})
    nearby = Nearby((_trainer_ad("AA:01", "SUITO 123"), Recorder().connect))
    app = RideApp(Choosing(path, nearby.connect, nearby.scan), Workout("W", (Steady(600, Watts(200)),)))
    async with app.run_test() as pilot:
        await _until(pilot, lambda: _digits(app, "elapsed") == "0:01")
        await pilot.press("d")
        await _until(pilot, lambda: isinstance(app.screen, DevicePicker))
        elapsed = app.screen_stack[0].query_one("#elapsed").query_one(Digits)
        await _until(pilot, lambda: elapsed.value == "0:02")
        await pilot.press("q")


async def test_with_devices_given_up_front_there_is_no_picker() -> None:
    app = RideApp({Source.TRAINER: Demo().trainer})
    async with app.run_test() as pilot:
        await pilot.press("d")
        await pilot.pause()
        assert not isinstance(app.screen, DevicePicker)
        assert "d" not in app.screen.active_bindings  # nor shown in the footer
