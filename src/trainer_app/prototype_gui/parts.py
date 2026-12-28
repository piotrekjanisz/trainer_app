"""PROTOTYPE: pieces the variants share. Marks and controls only; each variant has a layout of its own."""

import math
from collections.abc import Callable

import pygame

from trainer_app.devices import DEVICES
from trainer_app.link import Connected, Looking, Retrying
from trainer_app.modes import Erg, Resistance
from trainer_app.power_match import Correction, Learning, Level
from trainer_app.prototype_gui.canvas import Canvas, mix
from trainer_app.prototype_gui.state import State, zone
from trainer_app.readings import Source
from trainer_app.workout_ride import clock


def whole(value: float | None) -> str:
    return "––" if value is None else f"{value:.0f}"


def hms(seconds: float) -> str:
    return clock(int(seconds))


def zone_color(c: Canvas, watts: float | None, ftp: int) -> str:
    zones: list[str] = c.theme["zones"]  # type: ignore[assignment]
    return c["track"] if watts is None else zones[zone(watts, ftp)]


def off_target(c: Canvas, s: State) -> tuple[str, str]:
    """What to do about the power, in words and in a colour."""
    off = s.off_target
    if off is None:
        return "", c["ink3"]
    if s.in_target:
        return "On target", c["good"]
    return f"{abs(off):.0f} W {'over' if off > 0 else 'under'}", c["warn"]


def match_text(s: State) -> tuple[str, bool]:
    """Power match, and whether it needs attention."""
    match s.view.match:
        case Learning():
            return "Learning…", False
        case Correction(percent, level):
            return f"{percent:+.1f}%", level is not Level.OK
        case _:
            return "Off", False


def devices(c: Canvas, s: State, x: float, y: float, size: float = 18, align_right: bool = False) -> None:
    """A dot and a name for each device: filled when connected."""
    names = {Source.TRAINER: "Trainer", Source.HEART_RATE_STRAP: "Heart rate", Source.POWER_METER: "Power meter"}
    items = [(name, isinstance(s.statuses.get(source), Connected)) for source, name in names.items()]
    total = sum(c.width(name, size) + 42 for name, _ in items) - 24
    left = x - total if align_right else x
    for name, connected in items:
        if connected:
            c.dot(left + 5, y - size * 0.32, 5, c["good"])
        else:
            c.hollow_dot(left + 5, y - size * 0.32, 5, c["warn"], c["bg"])
        left += 18 + c.text(name, left + 18, y, size, c["ink2"] if connected else c["ink"]) + 24


def device_cards(c: Canvas, s: State, right: float, y: float, action: Callable[[], object]) -> None:
    """Each device: what it is, then its name and battery, or what is wrong. Press for the picker."""
    width = 196.0
    x = right - width * len(DEVICES)
    if c.hover(x, y - 30, width * len(DEVICES), 66):
        c.box(x - 6, y - 32, width * len(DEVICES) + 12, 70, c["surface"], 12)
    c.click(x, y - 30, width * len(DEVICES), 66, action)
    for source, device in DEVICES.items():
        label = "Power meter" if source is Source.POWER_METER else device.label
        match s.statuses.get(source):
            case Connected(name, _, details):
                c.dot(x + 12, y - 6, 6, c["good"])
                battery = details.removeprefix("battery ") if details.startswith("battery ") else ""
                room = width - 44 - (c.width(battery, 17) + 10 if battery else 0)
                used = c.text(name, x + 28, y + 24, 17, c["ink3"], max_width=room)
                c.text(battery, x + 38 + used, y + 24, 17, c["ink2"])
            case Retrying(reason):
                c.hollow_dot(x + 12, y - 6, 7, c["bad"], c["bg"])
                label = f"{label}, retrying"
                c.text(reason, x + 28, y + 24, 17, c["ink"], max_width=width - 36)
            case Looking():
                c.hollow_dot(x + 12, y - 6, 7, c["warn"], c["bg"])
                c.text("Looking…", x + 28, y + 24, 17, c["ink2"])
            case _:
                c.hollow_dot(x + 12, y - 6, 7, c["ink3"], c["bg"])
                c.text("Not chosen", x + 28, y + 24, 17, c["ink3"])
        c.text(label, x + 28, y, 19, c["ink"], "bold")
        x += width


def metric(c: Canvas, label: str, value: str, unit: str, x: float, y: float, size: float, align: str = "l",
           color: str = "") -> None:
    """A label over a number; `y` is the number's baseline."""
    c.text(label, x, y - size * 0.72 - size * 0.12 - 12, 20, c["ink2"], align=align)
    if align == "r":
        x -= c.text(unit, x, y, size * 0.3 + 6, c["ink3"], align="r") + 8 if unit else 0
        c.number(value, x, y, size, color or c["ink"], "r")
    else:
        width = c.number(value, x, y, size, color or c["ink"])
        if unit:
            c.text(unit, x + width + 8, y, size * 0.3 + 6, c["ink3"])


def chart(c: Canvas, s: State, x: float, y: float, w: float, h: float, start: float, end: float, *,
          bg: str, zones: bool, axes: bool, line: float = 2.5) -> None:
    """The workout's blocks and the power ridden, between two times. Target blocks sit on a shared baseline."""
    inside = [b for b in s.blocks if b.end > start and b.start < end]
    targets = [b.to_w for b in inside if b.to_w] + [b.from_w for b in inside if b.from_w]
    ridden = [p for t, p in s.history.items() if start <= t <= end]
    top = max([*(targets if s.running else []), *ridden, 100]) * 1.15
    span = max(1.0, end - start)

    def __draw(surface: pygame.Surface, k: float) -> None:
        def __at(t: float, watts: float) -> tuple[float, float]:
            return (t - start) / span * w * k, (h - watts / top * h) * k

        if axes:
            for watts in range(100, int(top), 100):
                level = __at(0, watts)[1]
                pygame.draw.line(surface, c["line"], (0, level), (w * k, level), max(2, round(k)))
        for block in s.blocks if s.running or s.done else []:
            if block.from_w is None or block.to_w is None or block.end <= start or block.start >= end:
                continue
            left, right = __at(block.start, block.from_w), __at(block.end, block.to_w)
            gap = min(k, (right[0] - left[0]) / 4)
            hue = zone_color(c, (block.from_w + block.to_w) / 2, s.ftp) if zones else c["block"]
            color = mix(bg, hue, (0.62 if zones else 1) if block.end > s.at else (0.34 if zones else 0.6))
            pygame.draw.polygon(surface, color, [(left[0] + gap, h * k), (left[0] + gap, left[1]),
                                                 (right[0] - gap, right[1]), (right[0] - gap, h * k)])
        # One point per pixel, joined with round strokes; a gap where no power came in.
        per = max(1, math.ceil(span / (w * c.u)))
        points: list[tuple[float, float]] = []
        radius = max(1, round(line * k / 2))
        first, last = int(max(0, start)), int(min(end, s.at))
        for second in range(first - first % per, last + 1, per):
            seen = [s.history[t] for t in range(second, second + per) if t in s.history]
            if not seen:
                points = []
                continue
            points.append(__at(max(start, second), sum(seen) / len(seen)))
            pygame.draw.circle(surface, c["ink"], points[-1], radius)
            if len(points) > 1:
                (x0, y0), (x1, y1) = points[-2:]
                length = math.hypot(x1 - x0, y1 - y0) or 1
                nx, ny = -(y1 - y0) / length * radius, (x1 - x0) / length * radius
                pygame.draw.polygon(surface, c["ink"], [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny),
                                                        (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)])

    key = ("chart", int(s.at), round(start), round(end), s.intensity, s.running, zones, bg, len(s.history))
    c.smooth(key, x, y, w, h, bg, __draw)
    if axes:
        c.box(x, y + h, w, 1.5, c["line"])
        for watts in range(100, int(top), 100):
            c.text(str(watts), x - 12, y + h - watts / top * h + 6, 17, c["ink3"], align="r")
        c.text("W", x - 12, y + h + 6, 17, c["ink3"], align="r")
        step = next(n for n in (30, 60, 120, 300, 600, 900, 1800, 3600) if span / n <= 9)
        t = math.ceil(start / step) * step
        while t <= end:
            if t >= 0:
                c.text(hms(t), x + (t - start) / span * w, y + h + 28, 17, c["ink3"], align="c")
            t += step
    if start <= s.at <= end and s.running:
        now = x + (s.at - start) / span * w
        c.box(now - 1.25, y - 8, 2.5, h + 8, c["ink"])
        c.dot(now, y - 8, 6, c["ink"])


def nudge_label(s: State) -> str:
    if s.running and not isinstance(s.mode, Resistance):
        return f"{s.intensity}%"
    return {Erg: lambda: f"{s.target_w:.0f} W", Resistance: lambda: f"{s.mode.percent:.0f}%"}.get(  # type: ignore
        type(s.mode), lambda: "––")()


def nudge_name(s: State) -> str:
    if isinstance(s.mode, Resistance):
        return "Resistance"
    return "Intensity" if s.running else "ERG target"
