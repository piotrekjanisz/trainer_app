"""PROTOTYPE: Focus, the layout chosen in #38, ported from prototype_gui's variant_a. Am I on target? One gauge,
readable from the saddle; the workout is a strip."""

import math
from collections.abc import Callable
from typing import Protocol

from trainer_app.devices import DEVICES
from trainer_app.link import Connected, Looking, Retrying
from trainer_app.modes import Erg, Resistance
from trainer_app.power_match import Correction, Learning, Level
from trainer_app.prototype_dpg.canvas import RGBA, ZONES, Canvas, Point, mix
from trainer_app.prototype_gui.state import State, zone
from trainer_app.readings import Source
from trainer_app.workout_ride import clock


class Actions(Protocol):
    def pause(self) -> None: ...
    def nudge(self, up: bool) -> None: ...
    def erg(self) -> None: ...
    def resistance(self) -> None: ...
    def match(self) -> None: ...
    def devices(self) -> None: ...
    def full_screen(self) -> None: ...


def focus(c: Canvas, s: State, act: Actions) -> None:
    margin = 56.0
    right = c.w - margin
    c.text(s.name, margin, 62, 26, c["ink"], "bold", max_width=420)
    controls = c.h - 54 - 44
    _controls(c, s, margin, controls, act)

    strip_h = 88.0
    strip_y = controls - strip_h - 22
    cy = 96 + (strip_y - 96) * 0.53
    radius = min(340.0, (strip_y - 110) * 0.55)
    cx = c.w / 2
    _device_cards(c, s, right + 16, 52, act.devices)
    _gauge(c, s, cx, cy, radius)

    c.number(_whole(s.view.shown.power_w), cx, cy + radius * 0.17, radius * 0.7, c["ink"], "c")
    c.text("watts", cx, cy + radius * 0.3, 24, c["ink3"], align="c")
    if s.target_w is not None:
        words, color = _off_target(c, s)
        width = c.width(words, 26, "bold") + 26
        c.dot(cx - width / 2 + 7, cy + radius * 0.5 - 9, 7, color)
        c.text(words, cx - width / 2 + 26, cy + radius * 0.5, 26, c["ink"], "bold")
    elif isinstance(s.mode, Resistance):
        c.text(f"Resistance {s.mode.percent:.0f}%", cx, cy + radius * 0.5, 26, c["ink"], "bold", "c")
    _match(c, s, cx, cy + radius * 0.70)

    # Left: time. Right: body. Both far enough out to stay clear of the gauge.
    workout = s.view.workout
    time = _hms(s.at) if workout is None else workout.interval_left
    time_size = min(164.0, 164 * (cx - radius - margin - 56) / c.number_width(time, 164))
    headline = "Workout done" if s.done else s.name if s.block is None else s.block.title or s.name
    c.text(headline, margin, cy - 122, 30, c["ink2"], max_width=cx - radius - margin - 50)
    ending = workout is not None and workout.ending_soon
    c.number(time, margin - 4, cy + 18, time_size, c["warn"] if ending else c["ink"])
    c.text("left in this step" if s.running else "ridden", margin, cy + 60, 24, c["ink3"])
    if s.next is not None:
        c.text("Next", margin, cy + 128, 20, c["ink3"])
        c.text(f"{_hms(s.next.seconds)} at {s.next.target}" if s.next.from_w else f"{_hms(s.next.seconds)} free ride",
               margin, cy + 160, 28, c["ink"], "bold")
    shown = s.view.shown
    _metric(c, "Cadence", _whole(shown.cadence_rpm), "rpm", right, cy - 74)
    _metric(c, "Heart rate", _whole(shown.heart_rate_bpm), "bpm", right, cy + 62)
    _metric(c, "Speed", "––" if shown.speed_kmh is None else f"{shown.speed_kmh:.1f}", "km/h", right, cy + 198)

    start, end = (0.0, s.total) if s.running else (max(0.0, s.at - 600), max(600.0, s.at))
    _strip(c, s, margin, strip_y, right - margin, strip_h, start, end)
    if s.running:
        c.text(f"{_hms(s.at)} of {_hms(s.total)}", margin, strip_y - 24, 20, c["ink2"])
        states = ["Paused"] if s.paused else []
        states += [f"Resistance {s.mode.percent:.0f}%"] if isinstance(s.mode, Resistance) else []
        states += [f"Intensity {s.intensity}%"] if s.intensity != 100 else []
        c.text("  ·  ".join(states), right, strip_y - 24, 20, c["ink"], "bold", "r")


def _whole(value: float | None) -> str:
    return "––" if value is None else f"{value:.0f}"


def _hms(seconds: float) -> str:
    return clock(int(seconds))


def _off_target(c: Canvas, s: State) -> tuple[str, RGBA]:
    """What to do about the power, in words and in a colour."""
    off = s.off_target
    if off is None:
        return "", c["ink3"]
    if s.in_target:
        return "On target", c["good"]
    return f"{abs(off):.0f} W {'over' if off > 0 else 'under'}", c["warn"]


def _gauge(c: Canvas, s: State, cx: float, cy: float, radius: float) -> None:
    """Power against the target, which is always at twelve o'clock: 40% off, either way, is the end of the arc."""
    sweep, scale, thick = 125.0, 0.40, 26.0
    target = s.target_w

    def __on(deg: float) -> Point:
        angle = math.radians(deg - 90)
        return cx + math.cos(angle) * radius, cy + math.sin(angle) * radius

    def __arc(from_deg: float, to_deg: float, color: RGBA, caps: bool = True) -> None:
        steps = max(2, int(abs(to_deg - from_deg)))
        c.line([__on(from_deg + (to_deg - from_deg) * i / steps) for i in range(steps + 1)], thick, color)
        for deg in (from_deg, to_deg) if caps else ():
            c.dot(*__on(deg), thick / 2, color)

    with c.kept("track", bool(target)) as stale:
        if stale:
            __arc(-sweep, sweep, c["track"])
            if target:
                band = 0.05 / scale * sweep
                __arc(-band, band, mix(c["track"], c["good"], 0.45), caps=False)
    if target:
        ratio = max(-1.0, min(1.0, (s.power / target - 1) / scale))
        __arc(-sweep, ratio * sweep, _off_target(c, s)[1])
        c.dot(*__on(ratio * sweep), 21, c["bg"])
        c.dot(*__on(ratio * sweep), 16, c["ink"])
        c.text("Target", cx, cy - radius * 0.66, 20, c["ink2"], align="c")
        c.number(f"{target:.0f}", cx, cy - radius * 0.66 + 44, 46, c["ink"], "c")


def _match(c: Canvas, s: State, cx: float, y: float) -> None:
    """The trainer's own power and power match, in the gauge's open end; only while a power meter is sending."""
    if not s.view.show_trainer_power:
        return
    label, value, color = "Match", "Off", None
    match s.view.match:
        case Learning():
            value = "Learning…"
        case Correction(percent, level):
            value = f"{percent:+.1f}%"
            if level is not Level.OK:
                too_far = level is Level.ERROR
                label, color = "Match, too far off" if too_far else "Match, far off", c["bad" if too_far else "warn"]
    c.text("Trainer", cx - 62, y, 17, c["ink3"], align="c")
    c.text(f"{_whole(s.view.trainer_power_w)} W", cx - 62, y + 28, 24, c["ink"], "bold", "c")
    c.text(label, cx + 62 + (24 if color else 0), y, 17, c["ink3"], align="c")
    c.text(value, cx + 62, y + 28, 24, c["ink"], "bold", "c")
    if color:
        c.dot(cx + 62 - c.width(value, 24, "bold") / 2 - 14, y + 20, 6, color)


def _metric(c: Canvas, label: str, value: str, unit: str, right: float, y: float) -> None:
    c.text(label, right, y - 89, 20, c["ink2"], align="r")
    c.number(value, right - c.text(unit, right, y, 33.6, c["ink3"], align="r") - 8, y, 92, c["ink"], "r")


def _device_cards(c: Canvas, s: State, right: float, y: float, action: Callable[[], object]) -> None:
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
                c.ring(x + 12, y - 6, 7, c["bad"])
                label = f"{label}, retrying"
                c.text(reason, x + 28, y + 24, 17, c["ink"], max_width=width - 36)
            case Looking():
                c.ring(x + 12, y - 6, 7, c["warn"])
                c.text("Looking…", x + 28, y + 24, 17, c["ink2"])
            case _:
                c.ring(x + 12, y - 6, 7, c["ink3"])
                c.text("Not chosen", x + 28, y + 24, 17, c["ink3"])
        c.text(label, x + 28, y, 19, c["ink"], "bold")
        x += width


def _strip(c: Canvas, s: State, x: float, y: float, w: float, h: float, start: float, end: float) -> None:
    """The workout's blocks in zone colours, and the power ridden, on a shared baseline."""
    key = (int(s.at), round(start), round(end), s.intensity, s.running, len(s.history))
    with c.kept("strip", key) as stale:
        if stale:
            _strip_items(c, s, x, y, w, h, start, end)
    if s.running:
        now = x + (s.at - start) / (end - start) * w
        c.box(now - 1.25, y - 8, 2.5, h + 8, c["ink"])
        c.dot(now, y - 8, 6, c["ink"])


def _strip_items(c: Canvas, s: State, x: float, y: float, w: float, h: float, start: float, end: float) -> None:
    blocks = s.blocks if s.running else []
    ridden = [p for t, p in s.history.items() if start <= t <= end]
    top = max([*(w for b in blocks for w in (b.from_w, b.to_w) if w), *ridden, 100]) * 1.15
    span = end - start

    def __at(t: float, watts: float) -> Point:
        return x + (t - start) / span * w, y + h - watts / top * h

    for block in blocks:
        if block.from_w is None or block.to_w is None or block.planned_w is None:
            continue
        (left, from_y), (right, to_y) = __at(block.start, block.from_w), __at(block.end, block.to_w)
        color = mix(c["bg"], ZONES[zone(block.planned_w, s.ftp)], 0.62 if block.end > s.at else 0.34)
        c.slope(left, right - 1 / c.u, from_y, to_y, y + h, color)
    per = max(1, math.ceil(span / (w * c.u)))  # one point per pixel; a gap where no power came in
    points: list[Point] = []
    for second in range(int(start) - int(start) % per, int(min(end, s.at)) + 1, per):
        seen = [s.history[t] for t in range(second, second + per) if t in s.history]
        if seen:
            points.append(__at(max(start, second), sum(seen) / len(seen)))
        else:
            c.line(points, 2.3, c["ink"])
            points = []
    c.line(points, 2.3, c["ink"])


def _controls(c: Canvas, s: State, x: float, y: float, act: Actions) -> None:
    """The ride's controls on the left, the window's on the right."""
    right = c.w - x
    if s.running:
        c.button("Resume" if s.paused else "Pause", x, y, 170, 54, act.pause, "space", primary=s.paused)
        x += 194
    value, name = "––", "ERG target"
    if isinstance(s.mode, Resistance):
        value, name = f"{s.mode.percent:.0f}%", "Resistance"
    elif s.running:
        value, name = f"{s.intensity}%", "Intensity"
    elif isinstance(s.mode, Erg):
        value = f"{s.mode.watts:.0f} W"
    c.button("−", x, y, 54, 54, lambda: act.nudge(False), size=30)
    c.text(value, x + 116, y + 30, 26, c["ink"], "bold", "c")
    c.text(name, x + 116, y + 50, 15, c["ink3"], align="c")
    c.button("+", x + 178, y, 54, 54, lambda: act.nudge(True), size=30)
    x += 256
    # The mode in use is filled in, so resistance during a workout is not missed.
    c.button("ERG", x, y, 110, 54, act.erg, "e", primary=isinstance(s.mode, Erg))
    c.button("Resistance", x + 122, y, 172, 54, act.resistance, "r", primary=isinstance(s.mode, Resistance))
    c.button("Power match", x + 318, y, 200, 54, act.match, "m")
    c.button("Full screen", right - 172, y, 172, 54, act.full_screen, "f")
