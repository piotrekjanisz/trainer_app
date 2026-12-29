"""The app's window: the ride on screen, and the rider's keys and clicks passed on to it.

One asyncio loop runs the ride and draws, so while a frame is drawn Bluetooth waits: a frame has to be quick, and one
that would look like the last is not drawn at all.
"""

import asyncio
import time
from collections.abc import Callable, Mapping
from typing import Never

import pygame

from trainer_app.drawing import Drawing, Frame
from trainer_app.modes import Erg, Resistance
from trainer_app.ride import Ride
from trainer_app.ride_control import Notice
from trainer_app.screen import Action

FRAME_S = 1 / 30
SIZE = (1440, 810)
LEAST_SIZE = (640, 360)
NOTICE_S = 5.0
MOST_NOTICES = 3
REPEAT_AFTER_MS, REPEAT_EVERY_MS = 350, 60

ARROWS = {
    pygame.K_LEFT: Action.LESS_POWER,
    pygame.K_RIGHT: Action.MORE_POWER,
    pygame.K_UP: Action.MORE_RESISTANCE,
    pygame.K_DOWN: Action.LESS_RESISTANCE,
}
LETTERS = {
    " ": Action.PAUSE,
    "e": Action.ERG,
    "r": Action.RESISTANCE,
    "m": Action.POWER_MATCH,
    "f": Action.FULL_SCREEN,
    "d": Action.DEVICES,
    "q": Action.QUIT,
}


class RideWindow:
    """The ride's listener."""

    def __init__(self, ride: Ride, hidden: bool = False, now: Callable[[], float] = time.monotonic) -> None:
        self.ride = ride
        self._hidden = hidden
        self._now = now
        self._notices: list[tuple[float, Notice]] = []  # each until when
        self._drawing = Drawing()
        self._drawn: Frame | None = None
        self._window: pygame.Window | None = None  # while it is open
        self._held: set[int] = set()  # the keys that are down
        self._mouse: tuple[int, int] | None = None  # None outside the window
        self._quitting = False
        self.full_screen = False

    async def run(self) -> None:
        """Until the rider quits, or it is cancelled; the devices are disconnected before it returns."""
        pygame.display.init()
        pygame.font.init()
        pygame.display.set_allow_screensaver(False)
        pygame.key.set_repeat(REPEAT_AFTER_MS, REPEAT_EVERY_MS)
        self._window = pygame.Window("trainer_app", SIZE, resizable=True, hidden=self._hidden, allow_high_dpi=True)
        self._window.minimum_size = LEAST_SIZE
        riding = asyncio.create_task(self.ride.run(self))
        try:
            await self._frames(self._window, riding)
        finally:
            self._quitting = True
            self._draw(self._window)
            riding.cancel()
            while not riding.done():
                pygame.event.pump()  # or the desktop would take the window for stuck
                await asyncio.wait({riding}, timeout=FRAME_S)
            self._window.destroy()
            self._window = None
            pygame.quit()
        if not riding.cancelled():
            riding.result()  # raises what ended it

    async def _frames(self, window: pygame.Window, riding: asyncio.Task[Never]) -> None:
        while not self._quitting and not riding.done():
            began = time.perf_counter()
            for event in pygame.event.get():
                self._handle(event)
            self._draw(window)
            await asyncio.sleep(max(0.001, FRAME_S - (time.perf_counter() - began)))

    def _draw(self, window: pygame.Window) -> None:
        surface = window.get_surface()
        frame = Frame.of(
            self.ride.view(), self.ride.statuses, surface.get_size(), self._over(), self.notices(), self._quitting
        )
        if frame != self._drawn:
            self._drawing.draw(surface, frame)
            window.flip()
            self._drawn = frame

    @property
    def pressable(self) -> Mapping[Action, pygame.Rect]:
        """Where what can be pressed is, in pixels."""
        return self._drawing.pressable

    # For the ride. Every frame looks at the ride afresh, so there is nothing to do when it changes.

    def ride_changed(self) -> None:
        pass

    def devices_changed(self) -> None:
        pass

    def tell(self, notice: Notice) -> None:
        self._notices = [*self._notices, (self._now() + NOTICE_S, notice)][-MOST_NOTICES:]

    def notices(self) -> tuple[Notice, ...]:
        """The ones to show now, oldest first."""
        return tuple(notice for until, notice in self._notices if self._now() < until)

    # Keys and clicks.

    def _handle(self, event: pygame.Event) -> None:
        match event.type:
            case pygame.QUIT | pygame.WINDOWCLOSE:
                self._do(Action.QUIT)
            case pygame.KEYDOWN:
                repeated = event.key in self._held
                self._held.add(event.key)
                self._key(event.key, event.unicode, repeated)
            case pygame.KEYUP:
                self._held.discard(event.key)
            case pygame.MOUSEBUTTONDOWN if event.button == 1:
                action = self._at(event.pos)
                if action is not None:
                    self._do(action)
            case pygame.MOUSEMOTION:
                self._mouse = event.pos
            case pygame.WINDOWLEAVE:
                self._mouse = None
            case pygame.WINDOWEXPOSED:
                self._drawn = None

    def _key(self, key: int, text: str, repeated: bool) -> None:
        if key in ARROWS:  # only these repeat while held
            self._do(ARROWS[key])
        elif repeated:
            return
        elif key == pygame.K_ESCAPE:
            self._set_full_screen(False)
        elif text.lower() in LETTERS:
            self._do(LETTERS[text.lower()])

    def _over(self) -> Action | None:
        return None if self._mouse is None else self._at(self._mouse)

    def _at(self, position: tuple[int, int]) -> Action | None:
        """What is there to press; the mouse is in the window's units, which are not pixels on a scaled display."""
        assert self._window is not None
        wide_px, high_px = self._window.get_surface().get_size()
        wide, high = self._window.size
        pixel = (position[0] * wide_px // wide, position[1] * high_px // high)
        for action, rect in self.pressable.items():
            if rect.collidepoint(pixel):
                return action if action is not Action.DEVICES or self.ride.can_choose else None
        return None

    def _do(self, action: Action) -> None:
        match action:
            case Action.PAUSE:
                self.ride.toggle_pause()
            case Action.ERG:
                if self.ride.erg():
                    self._ask(Erg)
            case Action.RESISTANCE:
                self._ask(Resistance)
            case Action.POWER_MATCH:
                self.ride.toggle_power_match()
            case Action.LESS_POWER | Action.MORE_POWER:
                self.ride.nudge_power(up=action is Action.MORE_POWER)
            case Action.LESS_RESISTANCE | Action.MORE_RESISTANCE:
                self.ride.nudge_resistance(up=action is Action.MORE_RESISTANCE)
            case Action.FULL_SCREEN:
                self._set_full_screen(not self.full_screen)
            case Action.DEVICES:
                if self.ride.can_choose:
                    self.tell(
                        Notice("Choosing devices comes with the dialogs: use the terminal app for now", "warning")
                    )
            case Action.QUIT:
                self._quitting = True

    def _ask(self, mode: type[Erg | Resistance]) -> None:
        kind = "watts" if mode is Erg else "a resistance"
        self.tell(Notice(f"Typing {kind} comes with the dialogs", "warning"))

    def _set_full_screen(self, full_screen: bool) -> None:
        assert self._window is not None
        if full_screen == self.full_screen:
            return
        self.full_screen = full_screen
        if full_screen:
            self._window.set_fullscreen(desktop=True)
        else:
            self._window.set_windowed()
