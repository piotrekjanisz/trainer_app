"""Real key and mouse events in a hidden window, riding the fake devices."""

import asyncio
import os
import signal
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import pygame
import pytest
from bleak.exc import BleakError
from fakes import FREE_RIDE, Nearby, Recorder, strap_ad, trainer_ad, until

from trainer_app.devices import remembered, simulator
from trainer_app.devices.advertisement import Advertisement
from trainer_app.devices.link import Connected
from trainer_app.devices.remembered import KnownDevice
from trainer_app.devices.rig import Rig
from trainer_app.devices.simulator import Demo
from trainer_app.gui.dialogs import DevicePicker, QuitQuestion
from trainer_app.gui.picker import Pick
from trainer_app.gui.screen import Action
from trainer_app.gui.window import RideWindow
from trainer_app.ride import Ride
from trainer_app.riding.modes import Erg, Resistance
from trainer_app.riding.readings import Source
from trainer_app.riding.ride_control import NO_ERG_WORKOUT, Notice
from trainer_app.riding.scaled_workout import ScaledWorkout
from trainer_app.workouts.workout import DEFAULT_RIDE, FreeRide, Steady, Watts, Workout

STEADY = Workout("W", (Steady(600, Watts(200)),))


@pytest.fixture(autouse=True)
def _no_display(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.02)
    yield
    pygame.quit()


@asynccontextmanager
async def _open(trainer: Recorder, workout: Workout = STEADY) -> AsyncIterator[RideWindow]:
    """The window with the trainer connected and drawn."""
    ride = Ride(Rig.fixed({Source.TRAINER: trainer.connect}), ScaledWorkout(workout), tick_s=0.05)
    window = RideWindow(ride, hidden=True)
    running = asyncio.create_task(window.run())
    try:
        await until(lambda: isinstance(ride.statuses.get(Source.TRAINER), Connected) and bool(window.pressable))
        yield window
        assert not running.done() or running.exception() is None
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)


KEYS = {
    "enter": pygame.K_RETURN,
    "left": pygame.K_LEFT,
    "right": pygame.K_RIGHT,
    "up": pygame.K_UP,
    "down": pygame.K_DOWN,
}


def _down(key: str) -> None:
    code = KEYS.get(key) or pygame.key.key_code(key)
    text = {"space": " ", "escape": "\x1b"}.get(key, key if len(key) == 1 else "")
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=code, unicode=text, mod=0))


def _up(key: str) -> None:
    code = KEYS.get(key) or pygame.key.key_code(key)
    pygame.event.post(pygame.event.Event(pygame.KEYUP, key=code, mod=0))


def _press(*keys: str) -> None:
    for key in keys:
        _down(key)
        _up(key)


def _click(window: RideWindow, action: Action | Pick) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=window.pressable[action].center))


async def test_q_disconnects_the_devices_and_closes_the_window() -> None:
    trainer = Recorder()
    ride = Ride(Rig.fixed({Source.TRAINER: trainer.connect}), FREE_RIDE)
    running = asyncio.create_task(RideWindow(ride, hidden=True).run())
    await until(lambda: isinstance(ride.statuses.get(Source.TRAINER), Connected))
    _press("q")
    await asyncio.wait_for(running, 2)
    assert (trainer.opened, trainer.closed) == (1, 1)


async def test_closing_the_window_quits_too() -> None:
    trainer = Recorder()
    ride = Ride(Rig.fixed({Source.TRAINER: trainer.connect}), FREE_RIDE)
    running = asyncio.create_task(RideWindow(ride, hidden=True).run())
    await until(lambda: isinstance(ride.statuses.get(Source.TRAINER), Connected))
    pygame.event.post(pygame.event.Event(pygame.QUIT))
    await asyncio.wait_for(running, 2)
    assert trainer.closed == 1


async def test_cancelling_it_as_ctrl_c_does_disconnects_the_devices() -> None:
    trainer = Recorder()
    async with _open(trainer):
        pass
    assert trainer.closed == 1


async def test_arrows_and_clicks_change_the_power_target_and_holding_an_arrow_repeats() -> None:
    trainer = Recorder()
    async with _open(trainer) as window:
        await until(lambda: trainer.received == [Erg(200)])
        _press("right")
        await until(lambda: trainer.received[-1] == Erg(202))
        _down("right")
        _down("right")  # what a held key sends
        _up("right")
        await until(lambda: trainer.received[-1] == Erg(206))
        _click(window, Action.LESS_POWER)
        await until(lambda: trainer.received[-1] == Erg(204))


async def test_up_and_down_change_the_resistance_in_a_free_ride_step() -> None:
    trainer = Recorder()
    async with _open(trainer, Workout("W", (FreeRide(600),))) as window:
        _press("up", "up", "down")
        await until(lambda: trainer.received[-1:] == [Resistance(1)])
        _click(window, Action.MORE_RESISTANCE)
        await until(lambda: trainer.received[-1] == Resistance(2))


async def test_holding_space_pauses_only_once() -> None:
    async with _open(Recorder()) as window:
        await until(lambda: not window.ride.view().stopped)
        _down("space")
        _down("space")
        _up("space")
        await until(lambda: window.ride.view().stopped)
        await asyncio.sleep(0.1)
        assert window.ride.view().stopped
        _click(window, Action.PAUSE)
        await until(lambda: not window.ride.view().stopped)


async def test_f_is_full_screen_and_escape_leaves_it_and_never_quits() -> None:
    async with _open(Recorder()) as window:
        _press("f")
        await until(lambda: window.full_screen)
        _press("escape")
        await until(lambda: not window.full_screen)
        _press("escape")
        _press("f")
        await until(lambda: window.full_screen)


async def test_at_most_three_notices_show_each_for_5_s(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100.0
    ride = Ride(Rig.fixed({}), FREE_RIDE)
    window = RideWindow(ride, hidden=True, now=lambda: now)
    for number in range(4):
        window.tell(Notice(str(number), "warning"))
        now += 1
    assert [notice.text for notice in window.notices()] == ["1", "2", "3"]
    now = 106.5
    assert [notice.text for notice in window.notices()] == ["2", "3"]
    now = 108
    assert window.notices() == ()


async def test_a_notice_of_the_ride_is_shown() -> None:
    async with _open(Recorder(erg=False)) as window:
        await until(lambda: [notice.text for notice in window.notices()] == [NO_ERG_WORKOUT])


async def test_e_asks_for_watts_and_enter_sends_them_while_the_rides_keys_do_nothing() -> None:
    trainer = Recorder()
    async with _open(trainer, DEFAULT_RIDE) as window:
        _press("e", "2", "q", "up", "0", "0", "enter")
        await until(lambda: trainer.received == [Resistance(0), Erg(200)])
        assert window.dialog is None


async def test_r_asks_for_a_resistance_and_a_click_on_set_sends_it() -> None:
    trainer = Recorder()
    async with _open(trainer, DEFAULT_RIDE) as window:
        _press("r", "4", "0")
        await until(lambda: Action.CONFIRM in window.pressable)
        assert Action.PAUSE not in window.pressable  # nothing behind a dialog can be pressed
        _click(window, Action.CONFIRM)
        await until(lambda: trainer.received == [Resistance(0), Resistance(40)])


async def test_escape_closes_the_entry_before_it_leaves_full_screen() -> None:
    trainer = Recorder()
    async with _open(trainer, DEFAULT_RIDE) as window:
        _press("f", "e", "2", "0", "escape")
        await until(lambda: window.full_screen and window.dialog is None)
        await asyncio.sleep(0.1)
        assert (window.full_screen, trainer.received) == (True, [Resistance(0)])
        _press("escape")
        await until(lambda: not window.full_screen)


@pytest.mark.parametrize("workout", [STEADY, DEFAULT_RIDE])
async def test_quitting_a_started_workout_asks_first_and_escape_stays(workout: Workout) -> None:
    async with _open(Recorder(), workout) as window:
        await until(lambda: window.ride.view().elapsed_s > 0)
        _press("q")
        await until(lambda: isinstance(window.dialog, QuitQuestion))
        _press("escape")
        await until(lambda: window.dialog is None)
        pygame.event.post(pygame.event.Event(pygame.QUIT))
        await until(lambda: isinstance(window.dialog, QuitQuestion))
        _press("enter")
        await until(lambda: not window.is_open)


async def test_quitting_in_an_extension_does_not_ask() -> None:
    async with _open(Recorder(), Workout("W", (FreeRide(0),))) as window:
        await until(lambda: window.ride.view().elapsed_s > 0)
        _press("q")
        await until(lambda: not window.is_open)


def _rows(window: RideWindow) -> list[tuple[str, str]]:
    assert isinstance(window.dialog, DevicePicker)
    return [
        ("None" if row.device is None else row.device.name, row.note)
        for section in window.dialog.sections
        for row in section.rows
    ]


@asynccontextmanager
async def _open_with(nearby: Nearby, path: Path) -> AsyncIterator[RideWindow]:
    window = RideWindow(Ride(Rig.remembered(path, nearby.connect), FREE_RIDE), nearby.scan, hidden=True)
    running = asyncio.create_task(window.run())
    try:
        await until(lambda: bool(window.pressable))
        yield window
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)


async def test_without_a_remembered_trainer_the_picker_opens_and_enter_picks_and_leaves_it_open(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    nearby = Nearby((trainer_ad("AA:01", "SUITO"), Recorder().connect), (strap_ad("BB:01", "Polar"), Demo().strap))
    async with _open_with(nearby, path) as window:
        await until(lambda: _rows(window) == [("SUITO", "-60 dBm"), ("Polar", "-55 dBm"), ("None", ""), ("None", "")])
        _press("enter")
        await until(lambda: _rows(window)[0] == ("SUITO", "in use"))
        assert remembered.load(path) == {Source.TRAINER: KnownDevice("AA:01", "SUITO")}
        _press("escape")
        await until(lambda: window.dialog is None and not nearby.scanning)


async def test_d_opens_the_picker_mid_ride_and_a_click_picks_another_trainer(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {Source.TRAINER: KnownDevice("AA:01", "SUITO")})
    old, new = Recorder(), Recorder()
    nearby = Nearby((trainer_ad("AA:01", "SUITO"), old.connect), (trainer_ad("AA:02", "KICKR"), new.connect))
    kickr = Pick(Source.TRAINER, KnownDevice("AA:02", "KICKR"))
    async with _open_with(nearby, path) as window:
        assert window.dialog is None
        _press("e", "2", "0", "0", "enter", "d")
        await until(lambda: kickr in window.pressable)
        _click(window, kickr)
        await until(lambda: new.received == [Erg(200)])
        _click(window, Action.CLOSE)
        await until(lambda: window.dialog is None and not nearby.scanning)


async def test_a_long_list_scrolls_to_the_highlight(tmp_path: Path) -> None:
    trainers = [trainer_ad(f"AA:{number:02}", f"T{number}") for number in range(40)]
    async with _open_with(Nearby(*((ad, Recorder().connect) for ad in trainers)), tmp_path / "devices.json") as window:
        last = Pick(Source.TRAINER, KnownDevice("AA:39", "T39"))
        await until(lambda: Pick(Source.TRAINER, KnownDevice("AA:00", "T0")) in window.pressable)
        assert last not in window.pressable
        _press(*["down"] * 39)
        await until(lambda: last in window.pressable)


async def test_a_scan_that_fails_is_told_and_the_ride_goes_on(tmp_path: Path) -> None:
    @asynccontextmanager
    async def __scan(seen: Callable[[Advertisement], None]) -> AsyncIterator[None]:
        raise BleakError("Bluetooth is off")
        yield

    window = RideWindow(
        Ride(Rig.remembered(tmp_path / "devices.json", Nearby().connect), FREE_RIDE), __scan, hidden=True
    )
    running = asyncio.create_task(window.run())
    await until(lambda: [n.text for n in window.notices()] == ["Cannot look for devices: Bluetooth is off"])
    _press("escape", "q")
    await asyncio.wait_for(running, 2)


async def test_with_the_demos_devices_there_is_no_picker() -> None:
    async with _open(Recorder(), DEFAULT_RIDE) as window:
        _press("d", "f")
        await until(lambda: window.full_screen)
        assert window.dialog is None


async def test_being_told_to_end_by_the_system_disconnects_without_asking() -> None:
    trainer = Recorder()
    async with _open(trainer) as window:
        await until(lambda: window.ride.view().elapsed_s > 0)
        os.kill(os.getpid(), signal.SIGTERM)
        await until(lambda: not window.is_open)
        assert trainer.closed == 1
