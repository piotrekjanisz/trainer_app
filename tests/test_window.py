"""Real key and mouse events in a hidden window, riding the fake devices."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager

import pygame
import pytest
from fakes import Recorder, until

from trainer_app import simulator
from trainer_app.link import Connected
from trainer_app.modes import Erg, Resistance
from trainer_app.readings import Source
from trainer_app.ride import Ride
from trainer_app.ride_control import NO_ERG_WORKOUT, Notice
from trainer_app.rig import Rig
from trainer_app.screen import Action
from trainer_app.window import RideWindow
from trainer_app.workout import FreeRide, Steady, Watts, Workout

STEADY = Workout("W", (Steady(600, Watts(200)),))


@pytest.fixture(autouse=True)
def _no_display(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.02)
    yield
    pygame.quit()


@asynccontextmanager
async def _open(trainer: Recorder, workout: Workout | None = STEADY) -> AsyncIterator[RideWindow]:
    """The window with the trainer connected and drawn."""
    ride = Ride(Rig.fixed({Source.TRAINER: trainer.connect}), workout, tick_s=0.05)
    window = RideWindow(ride, hidden=True)
    running = asyncio.create_task(window.run())
    try:
        await until(lambda: isinstance(ride.statuses.get(Source.TRAINER), Connected) and bool(window.pressable))
        yield window
        assert not running.done() or running.exception() is None
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)


KEYS = {"left": pygame.K_LEFT, "right": pygame.K_RIGHT, "up": pygame.K_UP, "down": pygame.K_DOWN}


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


def _click(window: RideWindow, action: Action) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=window.pressable[action].center))


async def test_q_disconnects_the_devices_and_closes_the_window() -> None:
    trainer = Recorder()
    ride = Ride(Rig.fixed({Source.TRAINER: trainer.connect}))
    running = asyncio.create_task(RideWindow(ride, hidden=True).run())
    await until(lambda: isinstance(ride.statuses.get(Source.TRAINER), Connected))
    _press("q")
    await asyncio.wait_for(running, 2)
    assert (trainer.opened, trainer.closed) == (1, 1)


async def test_closing_the_window_quits_too() -> None:
    trainer = Recorder()
    ride = Ride(Rig.fixed({Source.TRAINER: trainer.connect}))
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
    ride = Ride(Rig.fixed({}))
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
