"""PROTOTYPE, throwaway: can Dear PyGui look as nice as pygame-ce, and what does a frame cost?

The Focus ride screen (#38) in a Dear PyGui window, on the real Ride with the demo devices (never Bluetooth):

    uv run --group prototype python -m trainer_app.prototype_dpg [--free] [--at MM:SS] [--workout FILE]

Keys: space, e, r, m, d, f and q as in the app; arrows for - and +; x pretends trouble (a dropped sensor, and power
match far off). The same screen in pygame-ce: python -m trainer_app.prototype_gui
"""

import argparse
import asyncio
import contextlib
import os
import statistics
import time
from pathlib import Path

import dearpygui.dearpygui as dpg

from trainer_app import intervals_text
from trainer_app.config import config_path, read_settings
from trainer_app.devices import DEVICES, SENSORS
from trainer_app.modes import Erg, Resistance
from trainer_app.picker import Advertisement, section
from trainer_app.prototype_dpg.canvas import Canvas, mix, rgba
from trainer_app.prototype_dpg.focus import focus
from trainer_app.prototype_gui.state import Session, State
from trainer_app.readings import Source
from trainer_app.remembered import KnownDevice
from trainer_app.ride_control import Notice

FPS = 60
WORKOUT = """Warmup
- 8m ramp 50-75%
- 2m 55%

Threshold 4x
- 4m 105%
- 3m 55%

Sprints 3x
- 30s 150%
- 1m30s 50%

Cooldown
- 6m ramp 65-45%
"""
SEEN = [  # what a scan might find: the picker is a mock-up, as the demo's devices cannot be swapped
    Advertisement("1", "KICKR CORE 5A21", -52, frozenset({DEVICES[Source.TRAINER].service})),
    Advertisement("2", "Tacx Neo 2T", -78, frozenset({DEVICES[Source.TRAINER].service})),
    Advertisement("3", "HRM-Pro 431", -61, frozenset({DEVICES[Source.HEART_RATE_STRAP].service})),
    Advertisement("4", "ASSIOMA 17L", -57, frozenset({DEVICES[Source.POWER_METER].service})),
]
UP = {dpg.mvKey_Up, dpg.mvKey_Right, dpg.mvKey_Add, dpg.mvKey_Plus}
DOWN = {dpg.mvKey_Down, dpg.mvKey_Left, dpg.mvKey_Subtract, dpg.mvKey_Minus}
ENTER = {dpg.mvKey_Return, dpg.mvKey_NumPadEnter}
DIGITS = {first + n: str(n) for first in (dpg.mvKey_0, dpg.mvKey_NumPad0) for n in range(10)}


class App:
    def __init__(self, session: Session) -> None:
        self.session, self.ride = session, session.ride
        self.canvas = Canvas()
        self.entry: type[Erg | Resistance] | None = None
        self.typed = ""
        self.picking = False
        self.picks: dict[Source, KnownDevice] = {
            Source.TRAINER: KnownDevice("1", "KICKR CORE 5A21"),
            Source.HEART_RATE_STRAP: KnownDevice("3", "HRM-Pro 431"),
            Source.POWER_METER: KnownDevice("4", "ASSIOMA 17L"),
        }
        self.notices: list[tuple[float, Notice]] = []
        self.held: set[int] = set()

    # --- the ride's listener ---

    def ride_changed(self) -> None:
        self.session.sample()

    def devices_changed(self) -> None:
        pass  # every frame is drawn afresh

    def tell(self, notice: Notice) -> None:
        self.notices.append((time.monotonic() + 5, notice))

    # --- the rider's actions ---

    def pause(self) -> None:
        self.ride.toggle_pause()

    def nudge(self, up: bool) -> None:
        self.ride.nudge(up)

    def match(self) -> None:
        self.ride.toggle_power_match()

    def devices(self) -> None:
        self.picking = True

    def full_screen(self) -> None:
        dpg.toggle_viewport_fullscreen()

    def erg(self) -> None:
        if self.ride.erg():
            self.entry, self.typed = Erg, ""

    def resistance(self) -> None:
        self.entry, self.typed = Resistance, ""

    def close(self) -> None:
        self.entry, self.picking = None, False

    def apply(self) -> None:
        if self.entry is not None and self.typed:
            self.ride.target(self.entry(int(self.typed)))
        self.close()

    def pick(self, source: Source, device: KnownDevice | None) -> None:
        if device is None:
            self.picks.pop(source, None)
        else:
            self.picks[source] = device

    # --- input: Dear PyGui calls these from `handle`, on this thread ---

    def listen(self) -> None:
        with dpg.handler_registry():
            dpg.add_key_press_handler(callback=lambda _, key: self.pressed(key))
            dpg.add_key_release_handler(callback=lambda _, key: self.held.discard(key))
            dpg.add_mouse_click_handler(dpg.mvMouseButton_Left, callback=lambda: self.canvas.press())

    def handle(self) -> None:
        dpg.run_callbacks(dpg.get_callback_queue())

    def pressed(self, key: int) -> None:
        """A held key is reported again and again: that is only wanted for - and +, and backspace."""
        if key in self.held and key not in UP | DOWN | {dpg.mvKey_Back}:
            return
        self.held.add(key)
        self.key(key)

    def key(self, key: int) -> None:
        if self.entry is not None or self.picking:
            if key == dpg.mvKey_Escape or (self.picking and key == dpg.mvKey_D):
                self.close()
            elif key in ENTER:
                self.apply()
            elif key == dpg.mvKey_Back:
                self.typed = self.typed[:-1]
            elif key in DIGITS and len(self.typed) < 4:
                self.typed += DIGITS[key]
            return
        if key in UP | DOWN:
            self.nudge(key in UP)
            return
        actions = {dpg.mvKey_Spacebar: self.pause, dpg.mvKey_E: self.erg, dpg.mvKey_R: self.resistance,
                   dpg.mvKey_M: self.match, dpg.mvKey_D: self.devices, dpg.mvKey_F: self.full_screen,
                   dpg.mvKey_X: self.trouble, dpg.mvKey_Q: dpg.stop_dearpygui}
        if key in actions:
            actions[key]()

    def trouble(self) -> None:
        self.session.trouble = not self.session.trouble

    # --- drawing ---

    def draw(self) -> None:
        c = self.canvas
        c.begin()
        state = self.session.state()
        focus(c, state, self)
        if self.entry is not None or self.picking:
            c.hits = []  # nothing behind a dialog can be pressed
            c.box(0, 0, c.w, c.h, (0, 0, 0, 150))
            c.click(0, 0, c.w, c.h, self.close)
            if self.picking:
                self._picker()
            else:
                self._entry(state)
        self._notices()

    def _notices(self) -> None:
        c = self.canvas
        self.notices = [(until, notice) for until, notice in self.notices if until > time.monotonic()]
        for i, (_, notice) in enumerate(self.notices[-3:]):
            w = c.width(notice.text, 21) + 64
            x, y = (c.w - w) / 2, 24.0 + i * 64
            c.box(x, y, w, 54, c["raised"], 14)
            c.dot(x + 25, y + 27, 6, c["bad"] if notice.severity == "error" else c["warn"])
            c.text(notice.text, x + 44, y + 34, 21, c["ink"])

    def _entry(self, state: State) -> None:
        c, erg = self.canvas, self.entry is Erg
        w, h = 460.0, 320.0
        x, y = (c.w - w) / 2, (c.h - h) / 2 - 30
        c.box(x, y, w, h, c["surface"], 22)
        c.click(x, y, w, h, lambda: None)
        c.text("Hold a power" if erg else "Set a resistance", x + 36, y + 58, 28, c["ink"], "bold")
        hint = f"{self.typed and round(int(self.typed) / state.ftp * 100) or '––'}% of FTP" if erg else "0 to 100%"
        c.text(hint, x + w - 36, y + 58, 20, c["ink2"], align="r")
        c.box(x + 36, y + 84, w - 72, 120, c["bg"], 14)
        width = c.number(self.typed, x + 60, y + 174, 88, c["ink"])
        if time.monotonic() % 1 < 0.55:
            c.box(x + 64 + width, y + 108, 3, 72, c["ink"])
        c.text("W" if erg else "%", x + w - 60, y + 172, 40, c["ink3"], align="r")
        c.button("Cancel", x + 36, y + 234, 184, 56, self.close, "esc")
        c.button("Set", x + 240, y + 234, 184, 56, self.apply, "enter", primary=True)

    def _picker(self) -> None:
        c = self.canvas
        sections = [(source, device, section(device.service, source in SENSORS, self.picks.get(source), True, SEEN))
                    for source, device in DEVICES.items()]
        w, h = 620.0, 150.0 + sum(50 + 54 * len(rows) for _, _, rows in sections)
        x, y = (c.w - w) / 2, max(20.0, (c.h - h) / 2)
        c.box(x, y, w, h, c["surface"], 22)
        c.click(x, y, w, h, lambda: None)
        c.text("Devices", x + 36, y + 58, 30, c["ink"], "bold")
        c.text("Searching" + "." * (int(time.monotonic() * 2) % 4), x + w - 130, y + 56, 20, c["ink2"])
        top = y + 84
        for source, device, rows in sections:
            c.text(device.label if source is not Source.POWER_METER else "Power meter", x + 36, top + 28, 19, c["ink2"])
            top += 42
            for row in rows:
                chosen = row.device == self.picks.get(source)
                if chosen or c.hover(x + 20, top, w - 40, 50):
                    c.box(x + 20, top, w - 40, 50, c["raised"] if chosen else mix(c["surface"], c["raised"], 0.5), 12)
                if chosen:
                    c.dot(x + 46, top + 25, 9, c["ink"])
                    c.dot(x + 46, top + 25, 3.5, c["surface"])
                else:
                    c.ring(x + 46, top + 25, 9, c["ink3"])
                c.text("None" if row.device is None else row.device.name, x + 72, top + 33, 23, c["ink"])
                c.text(row.note, x + w - 40, top + 32, 18, c["ink2"], align="r")
                c.click(x + 20, top, w - 40, 50, lambda s=source, d=row.device: self.pick(s, d))
                top += 54
            top += 8
        c.button("Done", x + w - 176, y + h - 66, 140, 48, self.close, "esc", primary=True)


async def _frames(app: App, shot: Path | None, keys: str) -> None:
    drawing: list[float] = []
    shown: list[float] = []
    opened = time.monotonic()
    while dpg.is_dearpygui_running():
        began = time.perf_counter()
        app.handle()
        app.session.settle()
        app.draw()
        drawn = time.perf_counter()
        dpg.render_dearpygui_frame()
        now = time.perf_counter()
        drawing.append((drawn - began) * 1000)
        shown.append((now - began) * 1000)
        if shot is not None and time.monotonic() - opened > 2.5:
            if keys:
                app.key(dpg.mvKey_Spacebar if keys[0] == " " else getattr(dpg, f"mvKey_{keys[0].upper()}"))
                keys = keys[1:]
            else:
                app.draw()
                for _ in range(3):  # what is saved is what was on screen, a frame or two behind
                    dpg.render_dearpygui_frame()
                dpg.output_frame_buffer(str(shot))
                for _ in range(20):  # it is written while the next frames are drawn
                    dpg.render_dearpygui_frame()
                    await asyncio.sleep(0.02)
                break
        await asyncio.sleep(max(0.001, 1 / FPS - (now - began)))
    steady, whole = drawing[30:] or drawing, shown[30:] or shown
    print(f"{len(shown)} frames at {dpg.get_viewport_client_width()}x{dpg.get_viewport_client_height()}: "
          f"{statistics.median(whole):.1f} ms median, {statistics.quantiles(whole, n=100)[98]:.1f} ms p99, "
          f"{max(whole):.1f} ms worst, of which building it in Python {statistics.median(steady):.1f} ms median")


async def _run(app: App, shot: Path | None, keys: str) -> None:
    riding = asyncio.create_task(app.ride.run(app))
    frames = asyncio.create_task(_frames(app, shot, keys))
    await asyncio.wait({riding, frames}, return_when=asyncio.FIRST_COMPLETED)
    if riding.done():  # only ever by failing
        riding.result()
    frames.result()
    riding.cancel()  # disconnects the devices before it ends
    with contextlib.suppress(asyncio.CancelledError):
        await riding


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workout", type=Path, help="ride this workout instead of the built-in one")
    parser.add_argument("--free", action="store_true", help="without a workout")
    parser.add_argument("--at", default="19:20", help="how far into the ride to start, as MM:SS (0:00 for the start)")
    parser.add_argument("--size", default="1440x810")
    parser.add_argument("--shot", type=Path, help="save a screenshot here and quit")
    parser.add_argument("--keys", default="", help="with --shot: press these first")
    args = parser.parse_args()
    ftp = read_settings(config_path(os.environ, os.name == "nt")).ftp or 250
    workout = None
    if not args.free:
        parsed = intervals_text.read(args.workout) if args.workout else intervals_text.parse(WORKOUT, "4 x 4 threshold")
        workout = parsed.in_watts(ftp)
    session = Session(workout, ftp)
    minutes, seconds = args.at.split(":")
    session.wind(int(minutes) * 60 + int(seconds))
    width, height = (int(n) for n in args.size.split("x"))
    dpg.create_context()
    dpg.configure_app(manual_callback_management=True)  # so that callbacks come on this thread, not another one
    # Without vsync: waiting for the screen would hold up the event loop, and Bluetooth with it.
    dpg.create_viewport(title="trainer_app (Dear PyGui prototype)", width=width, height=height, vsync=False,
                        clear_color=rgba("#0E1116"), resizable=args.shot is None)
    app = App(session)
    app.listen()
    dpg.setup_dearpygui()
    dpg.show_viewport()
    dpg.render_dearpygui_frame()  # texts can be measured from the second frame
    session.go()
    try:
        asyncio.run(_run(app, args.shot, args.keys))
    finally:
        dpg.destroy_context()


if __name__ == "__main__":
    main()
