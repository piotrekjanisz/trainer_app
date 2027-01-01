"""The app's window: the ride on screen, and the rider's keys and clicks passed on to it.

One asyncio loop runs the ride and draws, so while a frame is drawn Bluetooth waits: a frame has to be quick, and one
that would look like the last is not drawn at all.
"""

import asyncio
import signal
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import replace
from typing import Never

import pygame
from bleak.exc import BleakError

from trainer_app.devices.advertisement import Advertisement, Scan
from trainer_app.gui.dialogs import DevicePicker, Dialog, QuitQuestion, TargetEntry
from trainer_app.gui.drawing import Drawing, Frame
from trainer_app.gui.picker import Pick, Section, sections
from trainer_app.gui.screen import Action
from trainer_app.ride import Ride
from trainer_app.riding.modes import Erg, Resistance
from trainer_app.riding.readings import Source
from trainer_app.riding.ride_control import Notice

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

    def __init__(
        self,
        ride: Ride,
        scan: Scan | None = None,
        ftp: int | None = None,
        hidden: bool = False,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        """`scan` is for the device picker, when the ride's devices can be chosen."""
        self.ride = ride
        self._scan = scan if ride.can_choose else None
        self._ftp = ftp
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
        self.dialog: Dialog | None = None  # in front of the ride, which goes on behind it
        self._seen: dict[str, Advertisement] = {}  # by the picker's scan, by address
        self._scanning: asyncio.Task[None] | None = None  # while the picker is open

    async def run(self) -> None:
        """Until the rider quits, or it is cancelled; the devices are disconnected before it returns."""
        with suppress(NotImplementedError):  # on Windows. Before SDL starts, which would take it for closing the window
            asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, self._end)
        pygame.display.init()
        pygame.font.init()
        pygame.display.set_allow_screensaver(False)
        pygame.key.set_repeat(REPEAT_AFTER_MS, REPEAT_EVERY_MS)
        self._window = pygame.Window("trainer_app", SIZE, resizable=True, hidden=self._hidden, allow_high_dpi=True)
        self._window.minimum_size = LEAST_SIZE
        riding = asyncio.create_task(self.ride.run(self))
        if Source.TRAINER not in self.ride.chosen:
            self._do(Action.DEVICES)
        try:
            await self._frames(self._window, riding)
        finally:
            self._quitting = True
            self._close_dialog()
            self._draw(self._window)
            riding.cancel()
            ending: set[asyncio.Task[Never] | asyncio.Task[None]] = {riding}
            if self._scanning is not None:
                ending.add(self._scanning)
            while not all(task.done() for task in ending):
                pygame.event.pump()  # or the desktop would take the window for stuck
                await asyncio.wait(ending, timeout=FRAME_S)
            self._window.destroy()
            self._window = None
            pygame.quit()
        if not riding.cancelled():
            riding.result()  # raises what ended it

    def _end(self) -> None:
        """Told to by the system: without asking."""
        self._quitting = True

    async def _frames(self, window: pygame.Window, riding: asyncio.Task[Never]) -> None:
        while not self._quitting and not riding.done():
            began = time.perf_counter()
            for event in pygame.event.get():
                self._handle(event)
            self._draw(window)
            await asyncio.sleep(max(0.001, FRAME_S - (time.perf_counter() - began)))

    def _draw(self, window: pygame.Window) -> None:
        if isinstance(self.dialog, DevicePicker):
            self.dialog = self.dialog.showing(self._sections())
        surface = window.get_surface()
        frame = Frame.of(
            self.ride.view(),
            self.ride.statuses,
            surface.get_size(),
            self._over(),
            self.notices(),
            self._quitting,
            self.dialog,
        )
        if frame != self._drawn:
            self._drawing.draw(surface, frame)
            window.flip()
            self._drawn = frame

    @property
    def is_open(self) -> bool:
        return self._window is not None

    @property
    def pressable(self) -> Mapping[Action | Pick, pygame.Rect]:
        """Where what can be pressed is, in pixels; only the dialog's while there is one."""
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
                pressed = self._at(event.pos)
                if isinstance(pressed, Pick):
                    self._pick(pressed)
                elif pressed is not None:
                    self._do(pressed)
            case pygame.MOUSEWHEEL if isinstance(self.dialog, DevicePicker):
                self.dialog = self.dialog.moved(-event.y)
            case pygame.MOUSEMOTION:
                self._mouse = event.pos
            case pygame.WINDOWLEAVE:
                self._mouse = None
            case pygame.WINDOWEXPOSED:
                self._drawn = None

    def _key(self, key: int, text: str, repeated: bool) -> None:
        if self.dialog is not None:
            self._dialog_key(self.dialog, key, text, repeated)
        elif key in ARROWS:  # only these repeat while held
            self._do(ARROWS[key])
        elif repeated:
            return
        elif key == pygame.K_ESCAPE:
            self._set_full_screen(False)
        elif text.lower() in LETTERS:
            self._do(LETTERS[text.lower()])

    def _over(self) -> Action | Pick | None:
        return None if self._mouse is None else self._at(self._mouse)

    def _at(self, position: tuple[int, int]) -> Action | Pick | None:
        """What is there to press; the mouse is in the window's units, which are not pixels on a scaled display."""
        assert self._window is not None
        wide_px, high_px = self._window.get_surface().get_size()
        wide, high = self._window.size
        pixel = (position[0] * wide_px // wide, position[1] * high_px // high)
        for action, rect in self.pressable.items():
            if rect.collidepoint(pixel):
                return action if action is not Action.DEVICES or self._scan is not None else None
        return None

    def _do(self, action: Action) -> None:
        match action:
            case Action.PAUSE:
                self.ride.toggle_pause()
            case Action.ERG:
                if self.ride.erg():
                    self.dialog = TargetEntry(Erg, self._ftp)
            case Action.RESISTANCE:
                self.dialog = TargetEntry(Resistance, self._ftp)
            case Action.POWER_MATCH:
                self.ride.toggle_power_match()
            case Action.LESS_POWER | Action.MORE_POWER:
                self.ride.nudge_power(up=action is Action.MORE_POWER)
            case Action.LESS_RESISTANCE | Action.MORE_RESISTANCE:
                self.ride.nudge_resistance(up=action is Action.MORE_RESISTANCE)
            case Action.FULL_SCREEN:
                self._set_full_screen(not self.full_screen)
            case Action.DEVICES:
                if self._scan is not None:
                    self._open_picker(self._scan)
            case Action.QUIT:
                if self._planned_steps_left():
                    self._close_dialog()
                    self.dialog = QuitQuestion()
                else:
                    self._quitting = True
            case Action.CONFIRM:
                self._confirm()
            case Action.CLOSE:
                self._close_dialog()

    def _planned_steps_left(self) -> bool:
        """In a workout the rider has started."""
        view = self.ride.view()
        return view.workout is not None and not view.workout.over and view.elapsed_s > 0

    # Dialogs.

    def _dialog_key(self, dialog: Dialog, key: int, text: str, repeated: bool) -> None:
        """The ride's keys do nothing meanwhile."""
        if isinstance(dialog, DevicePicker) and key in (pygame.K_UP, pygame.K_DOWN):
            self.dialog = dialog.moved(1 if key == pygame.K_DOWN else -1)
        elif repeated:
            return
        elif key == pygame.K_ESCAPE:
            self._do(Action.CLOSE)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self._do(Action.CONFIRM)
        elif isinstance(dialog, TargetEntry):
            self.dialog = dialog.erased() if key == pygame.K_BACKSPACE else dialog.typing(text)

    def _confirm(self) -> None:
        match self.dialog:
            case TargetEntry() as entry:
                target = entry.target()
                self._close_dialog()
                if target is not None:
                    self.ride.target(target)
            case QuitQuestion():
                self._quitting = True
            case DevicePicker() as picker:
                self._pick(picker.highlighted)

    def _close_dialog(self) -> None:
        self.dialog = None
        if self._scanning is not None:
            self._scanning.cancel()

    def _open_picker(self, scan: Scan) -> None:
        self._seen = {}
        self.dialog = DevicePicker(self._sections())
        self._scanning = asyncio.create_task(self._look_around(scan, self._scanning))

    async def _look_around(self, scan: Scan, before: asyncio.Task[None] | None) -> None:
        """Until cancelled; one scan at a time."""
        if before is not None:
            await asyncio.wait({before})
        try:
            async with scan(self._saw):
                await asyncio.Event().wait()
        except (BleakError, OSError) as error:
            self.tell(Notice(f"Cannot look for devices: {error}", "error"))

    def _saw(self, advertisement: Advertisement) -> None:
        self._seen[advertisement.address] = advertisement

    def _sections(self) -> list[Section]:
        return sections(list(self._seen.values()), self.ride.chosen, self.ride.statuses)

    def _pick(self, pick: Pick) -> None:
        """The picker stays open, for the other kinds."""
        if isinstance(self.dialog, DevicePicker):
            self.dialog = replace(self.dialog, moved_to=pick)
        self.ride.choose(pick.source, pick.device)

    def _set_full_screen(self, full_screen: bool) -> None:
        assert self._window is not None
        if full_screen == self.full_screen:
            return
        self.full_screen = full_screen
        if full_screen:
            self._window.set_fullscreen(desktop=True)
        else:
            self._window.set_windowed()
