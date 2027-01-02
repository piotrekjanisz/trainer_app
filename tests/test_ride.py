import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fakes import FREE_RIDE, Nearby, PowerMeterRecorder, Recorder, StrapRecorder, trainer_ad, until

from trainer_app.devices import remembered, rig, simulator
from trainer_app.devices.link import Connected
from trainer_app.devices.remembered import KnownDevice
from trainer_app.devices.rig import Rig
from trainer_app.ride import Ride
from trainer_app.riding.modes import Erg, Resistance
from trainer_app.riding.readings import Source
from trainer_app.riding.ride_control import NO_ERG_WORKOUT, Notice
from trainer_app.riding.scaled_workout import ScaledWorkout
from trainer_app.workouts.workout import Steady, Watts, Workout

TRAINER = Source.TRAINER


class Listener:
    """Records what the ride tells its front end."""

    def __init__(self) -> None:
        self.calls: list[str] = []  # "ride" and "devices", in order
        self.notices: list[Notice] = []

    def ride_changed(self) -> None:
        self.calls.append("ride")

    def devices_changed(self) -> None:
        self.calls.append("devices")

    def tell(self, notice: Notice) -> None:
        self.notices.append(notice)


@asynccontextmanager
async def _riding(ride: Ride, listener: Listener | None = None) -> AsyncIterator[Listener]:
    listener = listener or Listener()
    running = asyncio.create_task(ride.run(listener))
    await asyncio.sleep(0)  # run() is going: the ride's actions are only used then
    try:
        yield listener
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)


def _battery_percent(ride: Ride, source: Source) -> int | None:
    status = ride.statuses.get(source)
    return status.battery_percent if isinstance(status, Connected) else None


async def _connected(ride: Ride, source: Source = TRAINER) -> None:
    await until(lambda: isinstance(ride.statuses.get(source), Connected))


async def test_a_typed_target_reaches_the_trainer() -> None:
    trainer = Recorder()
    ride = Ride(Rig.fixed({TRAINER: trainer.connect}), FREE_RIDE)
    async with _riding(ride):
        await _connected(ride)
        ride.target(Erg(200))
        await until(lambda: trainer.received[-1:] == [Erg(200)])


async def test_changing_the_power_or_the_resistance_reaches_the_trainer() -> None:
    trainer = Recorder()
    ride = Ride(Rig.fixed({TRAINER: trainer.connect}), FREE_RIDE)
    async with _riding(ride):
        await _connected(ride)
        ride.target(Erg(200))
        ride.nudge_power(up=True)
        await until(lambda: trainer.received[-1:] == [Erg(205)])
        ride.target(Resistance(50))
        ride.nudge_resistance(up=False)
        await until(lambda: trainer.received[-1:] == [Resistance(49)])


async def test_the_ride_ticks_a_workout_on_to_its_next_target(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.05)  # the first pedal stroke starts the workout clock
    trainer = Recorder()
    workout = ScaledWorkout(Workout("W", (Steady(1, Watts(200)), Steady(60, Watts(300)))))
    ride = Ride(Rig.fixed({TRAINER: trainer.connect}), workout, tick_s=0.05)
    async with _riding(ride) as listener:
        await until(lambda: trainer.received == [Erg(200), Erg(300)])
        assert "ride" in listener.calls


async def test_a_sample_shows_in_the_view_and_repaints_the_ride_but_not_the_devices() -> None:
    strap = StrapRecorder(heart_rate=151)
    ride = Ride(Rig.fixed({Source.HEART_RATE_STRAP: strap.connect}), FREE_RIDE, tick_s=60)
    async with _riding(ride) as listener:
        await until(lambda: _battery_percent(ride, Source.HEART_RATE_STRAP) == 85)  # its last status change
        listener.calls.clear()
        await until(lambda: ride.view().shown.heart_rate_bpm == 151)
        await until(lambda: listener.calls != [])
        assert set(listener.calls) == {"ride"}


async def test_a_dropped_and_reconnected_trainer_gets_the_wanted_target_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rig, "RETRY_DELAY_S", 0.01)
    trainer = Recorder()
    ride = Ride(Rig.fixed({TRAINER: trainer.connect}), FREE_RIDE)
    async with _riding(ride):
        await _connected(ride)
        ride.target(Erg(200))
        await until(lambda: trainer.received[-1:] == [Erg(200)])
        trainer.drop()
        await until(lambda: trainer.opened == 2 and trainer.received[-2:] == [Erg(200), Erg(200)])


async def test_a_trainer_swapped_mid_ride_takes_the_target_without_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {TRAINER: KnownDevice("AA:01", "SUITO 123")})
    old, new = Recorder(), Recorder()
    nearby = Nearby((trainer_ad("AA:01", "SUITO 123"), old.connect), (trainer_ad("AA:02", "KICKR CORE"), new.connect))
    ride = Ride(Rig.remembered(path, nearby.connect), FREE_RIDE)
    async with _riding(ride) as listener:
        await _connected(ride)
        ride.target(Erg(200))
        await until(lambda: old.received[-1:] == [Erg(200)])
        listener.calls.clear()
        ride.choose(TRAINER, KnownDevice("AA:02", "KICKR CORE"))
        await until(lambda: new.received == [Erg(200)])
        assert ride.chosen == {TRAINER: KnownDevice("AA:02", "KICKR CORE")}
        assert "devices" in listener.calls


async def test_cancelling_the_ride_disconnects_every_device() -> None:
    trainer, strap, power_meter = Recorder(), StrapRecorder(heart_rate=151), PowerMeterRecorder(231, cadence_rpm=70)
    devices = {
        TRAINER: trainer.connect,
        Source.HEART_RATE_STRAP: strap.connect,
        Source.POWER_METER: power_meter.connect,
    }
    ride = Ride(Rig.fixed(devices), FREE_RIDE)
    async with _riding(ride):
        await until(lambda: all(isinstance(ride.statuses.get(source), Connected) for source in devices))
    assert (trainer.closed, strap.closed, power_meter.closed) == (1, 1, 1)


async def test_a_trainer_without_erg_in_a_workout_tells_the_rider_it_rides_in_resistance_mode() -> None:
    trainer = Recorder(erg=False)
    ride = Ride(Rig.fixed({TRAINER: trainer.connect}), ScaledWorkout(Workout("W", (Steady(60, Watts(200)),))))
    async with _riding(ride) as listener:
        await until(lambda: listener.notices != [])
        assert listener.notices == [Notice(NO_ERG_WORKOUT, "warning")]
        assert ride.view().wanted == Resistance(0)


async def test_a_pick_that_cannot_be_remembered_is_told_to_the_rider(tmp_path: Path) -> None:
    (tmp_path / "not a folder").write_text("")
    nearby = Nearby((trainer_ad("AA:01", "SUITO 123"), Recorder().connect))
    ride = Ride(Rig.remembered(tmp_path / "not a folder" / "devices.json", nearby.connect), FREE_RIDE)
    async with _riding(ride) as listener:
        ride.choose(TRAINER, KnownDevice("AA:01", "SUITO 123"))
        assert [notice.severity for notice in listener.notices] == ["warning"]
        assert listener.notices[0].text.startswith("Cannot remember the devices: ")
        await _connected(ride)
