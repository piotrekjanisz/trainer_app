import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import pytest
from textual.pilot import Pilot
from textual.widgets import Digits, Label, Sparkline

from trainer_app import ftms, readings, simulator, tui
from trainer_app.bluetooth import GattClient
from trainer_app.readings import Source
from trainer_app.simulator import Demo, SimulatedPowerMeter, SimulatedStrap, SimulatedTrainer
from trainer_app.tui import RideApp


class Recorder:
    """Connects to simulated trainers that send data, recording control writes and how connections end."""

    def __init__(self, rejected: ftms.OpCode | None = None) -> None:
        self.rejected = rejected
        self.written: list[str] = []
        self.opened = 0
        self.closed = 0
        self.drop: Callable[[], None] = lambda: None

    @asynccontextmanager
    async def connect(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        recorder = self

        class __Trainer(SimulatedTrainer):
            async def write_gatt_char(self, char_specifier: str, data: bytes, response: bool) -> None:
                recorder.written.append(data.hex())
                if data[0] == recorder.rejected:
                    self._notify(ftms.CONTROL_POINT, bytes([ftms.OpCode.RESPONSE, data[0], ftms.ResultCode.FAILED]))
                else:
                    await super().write_gatt_char(char_specifier, data, response)

        self.opened += 1
        self.drop = on_disconnect
        trainer = __Trainer()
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
