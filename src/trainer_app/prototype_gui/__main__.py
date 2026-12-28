"""PROTOTYPE, throwaway: what should a graphical ride screen look like?

Three variants of the ride screen in one pygame window, on the real Ride with the demo devices (never Bluetooth):

    uv run --group prototype python -m trainer_app.prototype_gui [--variant A|B|C] [--free] [--at MM:SS] [--light]

Left and right switch variants; the ride's keys are the terminal app's, plus t (light or dark), f (full screen)
and x (pretend trouble: a dropped sensor, and power match far off).
"""

import argparse
import asyncio
import contextlib
import os
import time
from pathlib import Path

import pygame

from trainer_app import intervals_text
from trainer_app.config import config_path, read_settings
from trainer_app.devices import DEVICES, SENSORS
from trainer_app.modes import Erg, Resistance
from trainer_app.picker import Advertisement, section
from trainer_app.prototype_gui.canvas import DARK, LIGHT, Canvas, mix
from trainer_app.prototype_gui.state import Session, State
from trainer_app.prototype_gui.variants import VARIANTS
from trainer_app.readings import Source
from trainer_app.remembered import KnownDevice
from trainer_app.ride_control import Notice

FPS = 30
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


class App:
    def __init__(self, session: Session, variant: str, light: bool) -> None:
        self.session, self.ride = session, session.ride
        self.variant = variant
        self.canvas = Canvas()
        self.canvas.theme = LIGHT if light else DARK
        self.entry: type[Erg | Resistance] | None = None
        self.typed = ""
        self.picking = False
        self.picks: dict[Source, KnownDevice] = {
            Source.TRAINER: KnownDevice("1", "KICKR CORE 5A21"),
            Source.HEART_RATE_STRAP: KnownDevice("3", "HRM-Pro 431"),
            Source.POWER_METER: KnownDevice("4", "ASSIOMA 17L"),
        }
        self.notices: list[tuple[float, Notice]] = []
        self.running = True

    # --- the ride's listener ---

    def ride_changed(self) -> None:
        self.session.sample()

    def devices_changed(self) -> None:
        pass  # every frame is drawn afresh

    def tell(self, notice: Notice) -> None:
        self.notices.append((time.monotonic() + 5, notice))

    # --- the rider's actions, also used by the variants' buttons ---

    def pause(self) -> None:
        self.ride.toggle_pause()

    def nudge(self, up: bool) -> None:
        self.ride.nudge(up)

    def devices(self) -> None:
        self.picking = True

    def full_screen(self) -> None:
        pygame.display.toggle_fullscreen()

    def match(self) -> None:
        self.ride.toggle_power_match()

    def set(self, mode: Erg | Resistance) -> None:
        self.ride.target(mode)

    def erg(self) -> None:
        if self.ride.erg():
            self.entry, self.typed = Erg, ""

    def resistance(self) -> None:
        self.entry, self.typed = Resistance, ""

    def close(self) -> None:
        self.entry, self.picking = None, False

    def apply(self) -> None:
        if self.entry is not None and self.typed:
            self.set(self.entry(int(self.typed)))
        self.close()

    def cycle(self, by: int) -> None:
        keys = list(VARIANTS)
        self.variant = keys[(keys.index(self.variant) + by) % len(keys)]

    def pick(self, source: Source, device: KnownDevice | None) -> None:
        if device is None:
            self.picks.pop(source, None)
        else:
            self.picks[source] = device

    def handle(self, event: pygame.event.Event) -> None:
        if event.type == pygame.QUIT:
            self.running = False
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for rect, action in reversed(self.canvas.hits):  # what was drawn last is on top
                if rect.collidepoint(event.pos):
                    action()
                    break
        elif event.type == pygame.KEYDOWN:
            self.key(event.key, event.unicode)

    def key(self, key: int, char: str) -> None:
        if self.entry is not None or self.picking:
            if key == pygame.K_ESCAPE or (self.picking and char == "d"):
                self.close()
            elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.apply()
            elif key == pygame.K_BACKSPACE:
                self.typed = self.typed[:-1]
            elif char.isdecimal() and char.isascii() and len(self.typed) < 4:
                self.typed += char
            return
        if key in (pygame.K_LEFT, pygame.K_RIGHT):
            self.cycle(1 if key == pygame.K_RIGHT else -1)
        elif key == pygame.K_UP or char == "+":
            self.nudge(True)
        elif key == pygame.K_DOWN or char == "-":
            self.nudge(False)
        elif char == " ":
            self.pause()
        elif char == "e":
            self.erg()
        elif char == "r":
            self.resistance()
        elif char == "m":
            self.match()
        elif char == "d":
            self.picking = True
        elif char == "t":
            self.canvas.theme = LIGHT if self.canvas.theme is DARK else DARK
        elif char == "f":
            self.full_screen()
        elif char == "x":
            self.session.trouble = not self.session.trouble
        elif char == "q":
            self.running = False

    # --- drawing ---

    def draw(self, surface: pygame.Surface) -> None:
        c = self.canvas
        c.begin(surface)
        state = self.session.state()
        VARIANTS[self.variant][1](c, state, self)
        self._switcher()
        if self.entry is not None or self.picking:
            c.hits = []  # nothing behind a dialog can be pressed
            shade = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
            shade.fill((0, 0, 0, 150))
            surface.blit(shade, (0, 0))
            c.click(0, 0, c.w, c.h, self.close)
            if self.picking:
                self._picker()
            else:
                self._entry(state)
        self._notices()

    def _switcher(self) -> None:
        """Not part of the design: the prototype's own bar."""
        c, label = self.canvas, f"{self.variant}  {VARIANTS[self.variant][0]}"
        w, h = 300.0, 46.0
        x, y = (c.w - w) / 2, c.h - h - 12
        c.box(x, y, w, h, "#FF3D9A", h / 2)
        c.text(label, c.w / 2, y + 31, 22, "#1A0010", "bold", "c")
        for left, sign, by in ((x, "‹", -1), (x + w - 60, "›", 1)):
            c.text(sign, left + 30, y + 33, 34, "#1A0010", "bold", "c")
            c.click(left, y, 60, h, lambda by=by: self.cycle(by))

    def _notices(self) -> None:
        c = self.canvas
        self.notices = [(until, notice) for until, notice in self.notices if until > time.monotonic()]
        for i, (_, notice) in enumerate(self.notices[-3:]):
            w = c.width(notice.text, 21) + 64
            x, y = (c.w - w) / 2, 24 + i * 64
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
        unit = "W" if erg else "%"
        width = c.number(self.typed, x + 60, y + 174, 88, c["ink"]) if self.typed else 0
        if time.monotonic() % 1 < 0.55:
            c.box(x + 64 + width, y + 108, 3, 72, c["ink"])
        c.text(unit, x + w - 60, y + 172, 40, c["ink3"], align="r")
        c.button("Cancel", x + 36, y + 234, 184, 56, self.close, "esc")
        c.button("Set", x + 240, y + 234, 184, 56, self.apply, "enter", primary=True)

    def _picker(self) -> None:
        c = self.canvas
        w, x, y = 620.0, (c.w - 620) / 2, 70.0
        sections = [(source, device, section(device.service, source in SENSORS, self.picks.get(source), True, SEEN))
                    for source, device in DEVICES.items()]
        h = 150 + sum(50 + 54 * len(rows) for _, _, rows in sections)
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
                if c.hover(x + 20, top, w - 40, 50) or chosen:
                    c.box(x + 20, top, w - 40, 50, c["raised"] if chosen else mix(c["surface"], c["raised"], 0.5), 12)
                c.hollow_dot(x + 46, top + 25, 9, c["ink"] if chosen else c["ink3"],
                             c["raised"] if chosen else c["surface"])
                if chosen:
                    c.dot(x + 46, top + 25, 9, c["ink"])
                    c.dot(x + 46, top + 25, 3.5, c["surface"])
                c.text("None" if row.device is None else row.device.name, x + 72, top + 33, 23, c["ink"])
                c.text(row.note, x + w - 40, top + 32, 18, c["ink2"], align="r")
                c.click(x + 20, top, w - 40, 50, lambda s=source, d=row.device: self.pick(s, d))
                top += 54
            top += 8
        c.button("Done", x + w - 176, y + h - 66, 140, 48, self.close, "esc", primary=True)


async def _frames(app: App, shot: Path | None, keys: str) -> None:
    frames, spent = 0, 0.0
    opened = time.monotonic()
    while app.running:
        for event in pygame.event.get():
            app.handle(event)
        app.session.settle()
        began = time.perf_counter()
        app.draw(pygame.display.get_surface())
        pygame.display.flip()
        spent, frames = spent + time.perf_counter() - began, frames + 1
        if shot is not None and time.monotonic() - opened > 2.5:
            if keys:
                app.key(0, keys[0])
                keys = keys[1:]
                continue
            app.draw(pygame.display.get_surface())
            pygame.image.save(pygame.display.get_surface(), shot)
            print(f"{shot}: {spent / frames * 1000:.1f} ms a frame")
            return
        await asyncio.sleep(max(0.001, 1 / FPS - (time.perf_counter() - began)))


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
    parser.add_argument("--variant", choices=VARIANTS, default="A")
    parser.add_argument("--workout", type=Path, help="ride this workout instead of the built-in one")
    parser.add_argument("--free", action="store_true", help="without a workout")
    parser.add_argument("--at", default="19:20", help="how far into the ride to start, as MM:SS (0:00 for the start)")
    parser.add_argument("--light", action="store_true")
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
    pygame.display.init()
    pygame.font.init()
    pygame.display.set_caption("trainer_app (prototype)")
    pygame.display.set_mode(tuple(int(n) for n in args.size.split("x")), pygame.RESIZABLE)
    pygame.key.set_repeat(350, 60)
    session.go()
    asyncio.run(_run(App(session, args.variant, args.light), args.shot, args.keys))
    pygame.quit()


if __name__ == "__main__":
    main()
