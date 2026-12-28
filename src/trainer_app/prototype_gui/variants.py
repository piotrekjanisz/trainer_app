"""PROTOTYPE: three ride screens. They disagree on what the rider looks at first:

A  Focus     am I on target? One gauge, readable from the saddle; the workout is a strip.
B  Timeline  where am I in the workout? The chart is the screen; the numbers are a row above it.
C  Coach     what do I do now, and what comes next? A running step list, and a chart of just this step.
"""

import math

import pygame

from trainer_app.modes import Erg, Resistance
from trainer_app.power_match import Correction, Level
from trainer_app.prototype_gui.canvas import Canvas, mix
from trainer_app.prototype_gui.parts import (
    chart,
    device_cards,
    devices,
    hms,
    match_text,
    metric,
    nudge_label,
    nudge_name,
    off_target,
    whole,
    zone_color,
)
from trainer_app.prototype_gui.state import Block, State, zone


def _left(s: State) -> str:
    return "––" if s.view.workout is None else s.view.workout.interval_left


def _ending(c: Canvas, s: State) -> str:
    return c["warn"] if s.view.workout is not None and s.view.workout.ending_soon else c["ink"]


def _headline(s: State) -> str:
    if s.block is not None:
        return s.block.title or s.name
    return "Workout done" if s.done else s.name


# ---------------------------------------------------------------------------------------------------- A


def variant_a(c: Canvas, s: State, act) -> None:  # type: ignore[no-untyped-def]
    """Focus."""
    margin, foot = 56, c.h - 74
    c.text(s.name, margin, 62, 26, c["ink"], "bold", max_width=420)
    controls = foot - 58
    _focus_controls(c, s, margin, controls, act)

    strip_h = 88
    strip_y = controls - strip_h - 22
    cy = 96 + (strip_y - 96) * 0.53
    radius = min(340.0, (strip_y - 110) * 0.55)
    cx = c.w / 2
    _gauge(c, s, cx, cy, radius)
    device_cards(c, s, c.w - margin + 16, 52, act.devices)  # after the gauge, whose square reaches under it

    c.number(whole(s.view.shown.power_w), cx, cy + radius * 0.17, radius * 0.7, c["ink"], "c")
    c.text("watts", cx, cy + radius * 0.3, 24, c["ink3"], align="c")
    if s.target_w is not None:
        words, color = off_target(c, s)
        width = c.width(words, 26, "bold") + 26
        c.dot(cx - width / 2 + 7, cy + radius * 0.5 - 9, 7, color)
        c.text(words, cx - width / 2 + 26, cy + radius * 0.5, 26, c["ink"], "bold")
    elif isinstance(s.mode, Resistance):
        c.text(f"Resistance {s.mode.percent:.0f}%", cx, cy + radius * 0.5, 26, c["ink"], "bold", "c")
    _match(c, s, cx, cy + radius * 0.74)

    # Left: time. Right: body. Both far enough out to stay clear of the gauge.
    time = _left(s) if s.running else hms(s.at)
    time_size = min(164.0, 164 * (cx - radius - margin - 56) / c.number_width(time, 164))
    if s.running:
        c.text(_headline(s), margin, cy - 122, 30, c["ink2"], max_width=cx - radius - margin - 50)
        c.number(time, margin - 4, cy + 18, time_size, _ending(c, s))
        c.text("left in this step", margin, cy + 60, 24, c["ink3"])
        if s.next is not None:
            c.text("Next", margin, cy + 128, 20, c["ink3"])
            c.text(f"{hms(s.next.seconds)} at {s.next.target}" if s.next.from_w else f"{hms(s.next.seconds)} free ride",
                   margin, cy + 160, 28, c["ink"], "bold")
    else:
        c.text(_headline(s), margin, cy - 122, 30, c["ink2"])
        c.number(time, margin - 4, cy + 18, time_size, c["ink"])
        c.text("ridden", margin, cy + 60, 24, c["ink3"])
    right = c.w - margin
    metric(c, "Cadence", whole(s.view.shown.cadence_rpm), "rpm", right, cy - 74, 92, "r")
    metric(c, "Heart rate", whole(s.view.shown.heart_rate_bpm), "bpm", right, cy + 62, 92, "r")
    speed = s.view.shown.speed_kmh
    metric(c, "Speed", "––" if speed is None else f"{speed:.1f}", "km/h", right, cy + 198, 92, "r")

    if s.running:
        chart(c, s, margin, strip_y, c.w - 2 * margin, strip_h, 0, s.total, bg=c["bg"], zones=True, axes=False,
              line=1.8)
        c.text(f"{hms(s.at)} of {hms(s.total)}", margin, strip_y - 24, 20, c["ink2"])
        states = ["Paused"] if s.paused else []
        states += [f"Resistance {s.mode.percent:.0f}%"] if isinstance(s.mode, Resistance) else []
        states += [f"Intensity {s.intensity}%"] if s.intensity != 100 else []
        state = "  ·  ".join(states)
        c.text(state, right, strip_y - 24, 20, c["ink"], "bold", "r")
    else:
        chart(c, s, margin, strip_y, c.w - 2 * margin, strip_h, max(0, s.at - 600), max(600, s.at), bg=c["bg"],
              zones=True, axes=False)


def _match(c: Canvas, s: State, cx: float, y: float) -> None:
    """The trainer's own power and power match, in the gauge's open end; only while a power meter is sending."""
    if not s.view.show_trainer_power:
        return
    match, attention = match_text(s)
    too_far = isinstance(s.view.match, Correction) and s.view.match.level is Level.ERROR
    for x, label, value in ((cx - 62, "Trainer", f"{whole(s.view.trainer_power_w)} W"), (cx + 62, "Match", match)):
        if label == "Match" and attention:
            label = "Match, too far off" if too_far else "Match, far off"
            c.dot(x - c.width(value, 24, "bold") / 2 - 14, y + 20, 6, c["bad"] if too_far else c["warn"])
        c.text(label, x if value != match or not attention else x + 24, y, 17, c["ink3"], align="c")
        c.text(value, x, y + 28, 24, c["ink"], "bold", "c")


def _focus_controls(c: Canvas, s: State, x: float, y: float, act) -> None:  # type: ignore[no-untyped-def]
    """The ride's controls on the left, the window's on the right."""
    right = c.w - x
    if s.running:
        c.button("Resume" if s.paused else "Pause", x, y, 170, 54, act.pause, "space", primary=s.paused)
        x += 194
    c.button("−", x, y, 54, 54, lambda: act.nudge(False), size=30)
    c.text(nudge_label(s), x + 116, y + 30, 26, c["ink"], "bold", "c")
    c.text(nudge_name(s), x + 116, y + 50, 15, c["ink3"], align="c")
    c.button("+", x + 178, y, 54, 54, lambda: act.nudge(True), size=30)
    x += 256
    # The mode in use is filled in, so resistance during a workout is not missed.
    for label, key, width, mode, action in (("ERG", "e", 110, Erg, act.erg),
                                            ("Resistance", "r", 172, Resistance, act.resistance)):
        c.button(label, x, y, width, 54, action, key, primary=isinstance(s.mode, mode))
        x += width + 12
    c.button("Power match", x + 12, y, 200, 54, act.match, "m")
    c.button("Full screen", right - 172, y, 172, 54, act.full_screen, "f")
    c.button("Devices", right - 334, y, 150, 54, act.devices, "d")


def _gauge(c: Canvas, s: State, cx: float, cy: float, radius: float) -> None:
    """Power against the target, which is always at twelve o'clock: 40% off, either way, is the end of the arc."""
    sweep, scale, thick = 125.0, 0.40, 26.0
    target = s.target_w
    ratio = 0.0 if not target else max(-1.0, min(1.0, (s.power / target - 1) / scale))
    color = off_target(c, s)[1]
    size = radius * 2 + 40

    def __draw(surface: pygame.Surface, k: float) -> None:
        middle = size / 2 * k

        def __arc(from_deg: float, to_deg: float, hue: object, r: float, width: float, caps: bool = True) -> None:
            def __on(deg: float, at: float) -> tuple[float, float]:
                a = math.radians(deg - 90)
                return middle + math.cos(a) * at * k, middle + math.sin(a) * at * k

            steps = max(2, int(abs(to_deg - from_deg) * 3))
            degrees = [from_deg + (to_deg - from_deg) * i / steps for i in range(steps + 1)]
            pygame.draw.polygon(surface, hue, [__on(d, r + width / 2) for d in degrees]
                                + [__on(d, r - width / 2) for d in reversed(degrees)])
            for deg in (from_deg, to_deg) if caps else ():
                pygame.draw.circle(surface, hue, __on(deg, r), width / 2 * k)

        __arc(-sweep, sweep, c["track"], radius, thick)
        if target:
            band = 0.05 / scale * sweep
            __arc(-band, band, mix(c["track"], c["good"], 0.45), radius, thick, caps=False)
            __arc(-sweep, ratio * sweep, color, radius, thick)
            a = math.radians(ratio * sweep - 90)
            tip = (middle + math.cos(a) * radius * k, middle + math.sin(a) * radius * k)
            pygame.draw.circle(surface, c["bg"], tip, 21 * k)
            pygame.draw.circle(surface, c["ink"], tip, 16 * k)

    key = ("gauge", round(ratio * 300), color, bool(target), c["bg"])
    c.smooth(key, cx - size / 2, cy - size / 2, size, size, c["bg"], __draw, over=4)
    if target:
        c.text("Target", cx, cy - radius * 0.66, 20, c["ink2"], align="c")
        c.number(f"{target:.0f}", cx, cy - radius * 0.66 + 44, 46, c["ink"], "c")


# ---------------------------------------------------------------------------------------------------- B


def variant_b(c: Canvas, s: State, act) -> None:  # type: ignore[no-untyped-def]
    """Timeline."""
    margin, foot = 48.0, c.h - 74
    shown = s.view.shown
    cells = [("Power", whole(shown.power_w), "W")]
    if s.target_w is not None:
        cells.append(("Target", whole(s.target_w), "W"))
    cells += [("Cadence", whole(shown.cadence_rpm), "rpm"), ("Heart rate", whole(shown.heart_rate_bpm), "bpm"),
              ("Speed", "––" if shown.speed_kmh is None else f"{shown.speed_kmh:.1f}", "km/h")]
    first = 330.0
    pitch = (c.w - 2 * margin - first) / (len(cells) - 1)
    for i, (label, value, unit) in enumerate(cells):
        x = margin if i == 0 else margin + first + (i - 1) * pitch
        metric(c, label, value, unit, x, 152, 112 if i == 0 else 84)
        if i:
            c.box(x - 32, 54, 1.5, 96, c["line"])
    if s.target_w is not None:
        words, color = off_target(c, s)
        label = c.width("Power", 20)
        c.dot(margin + label + 24, 40, 6, color)
        c.text(words, margin + label + 38, 47, 20, c["ink"], "bold")

    y = 206.0
    c.box(margin, y - 18, c.w - 2 * margin, 1.5, c["line"])
    c.text(_headline(s), margin, y + 48, 40, c["ink"], "bold")
    if s.block is not None:
        percent = "" if s.target_w is None else f" ({s.target_w / s.ftp * 100:.0f}%)"
        line = f"{whole(s.target_w)} W{percent}" if s.target_w is not None else "Free ride"
        line += f"  ·  then {hms(s.next.seconds)} at {s.next.target}" if s.next else "  ·  last step"
        if s.intensity != 100:
            line += f"  ·  intensity {s.intensity}%"
        c.text(line, margin, y + 82, 24, c["ink2"])
        c.number(_left(s), c.w - margin, y + 82, 104, _ending(c, s), "r")
        c.text("Paused" if s.paused else "left in step", c.w - margin - c.number_width(_left(s), 104) - 20, y + 82, 22,
               c["ink"] if s.paused else c["ink3"], align="r")
    else:
        c.text("Last 10 minutes", margin, y + 82, 24, c["ink2"])
        c.number(hms(s.at), c.w - margin, y + 82, 104, c["ink"], "r")

    controls = foot - 58
    left, top = margin + 52, y + 142
    width, height = c.w - left - margin, controls - 62 - (y + 142)
    start, end = (0.0, s.total) if s.running else (max(0.0, s.at - 600), max(600.0, s.at))
    chart(c, s, left, top, width, height, start, end, bg=c["bg"], zones=True, axes=True)
    if s.running:
        _zone_labels(c, s, left, top + height, width)
    _tooltip(c, s, left, top, width, height, start, end)

    x = margin
    if s.running:
        c.button("Resume" if s.paused else "Pause", x, controls, 170, 54, act.pause, "space", primary=True)
        x += 186
    c.button("−", x, controls, 54, 54, lambda: act.nudge(False), size=30)
    c.text(nudge_label(s), x + 124, controls + 30, 26, c["ink"], "bold", "c")
    c.text(nudge_name(s), x + 124, controls + 50, 15, c["ink3"], align="c")
    c.button("+", x + 194, controls, 54, 54, lambda: act.nudge(True), size=30)
    x += 268
    c.button("ERG", x, controls, 110, 54, act.erg, "e")
    c.button("Resistance", x + 122, controls, 172, 54, act.resistance, "r")
    match, attention = match_text(s)
    c.button("Power match", x + 306, controls, 200, 54, act.match, "m")
    if attention:
        c.dot(x + 530, controls + 28, 6, c["warn"])
    c.text(match, x + (546 if attention else 524), controls + 35, 22, c["ink2"])
    devices(c, s, c.w - margin, controls + 35, align_right=True)


def _zone_labels(c: Canvas, s: State, x: float, bottom: float, w: float) -> None:
    for b in s.blocks:
        width = (b.end - b.start) / s.total * w
        if b.from_w is not None and b.to_w is not None and width > 44:
            name = f"Z{zone((b.from_w + b.to_w) / 2, s.ftp) + 1}"
            middle = (b.start + b.end) / 2
            if abs(middle - s.at) / s.total * w > 22:  # clear of the now line
                c.text(name, x + middle / s.total * w, bottom - 14, 18, c["ink"], "bold", "c")


def _tooltip(c: Canvas, s: State, x: float, y: float, w: float, h: float, start: float, end: float) -> None:
    if not c.hover(x, y, w, h):
        return
    t = start + (c.mouse[0] - x) / w * (end - start)
    block = next((b for b in s.blocks if b.start <= t < b.end), None) if s.running else None
    c.box(c.mouse[0], y, 1.5, h, c["ink3"])
    rows = [("Time", hms(t))]
    if block is not None:
        rows.append(("Target", block.target))
    if int(t) in s.history:
        rows.append(("Power", f"{s.history[int(t)]:.0f} W"))
    bx = min(c.mouse[0] + 16, x + w - 210)
    c.box(bx, y + 8, 210, 22 + 28 * len(rows), c["raised"], 10)
    for i, (label, value) in enumerate(rows):
        c.text(label, bx + 16, y + 36 + 28 * i, 19, c["ink2"])
        c.text(value, bx + 194, y + 36 + 28 * i, 19, c["ink"], "bold", "r")


# ---------------------------------------------------------------------------------------------------- C


def variant_c(c: Canvas, s: State, act) -> None:  # type: ignore[no-untyped-def]
    """Coach."""
    side = 440.0
    c.box(0, 0, side, c.h, c["surface"])
    if s.running:
        _step_list(c, s, side)
    else:
        _manual_side(c, s, side, act)
    c.box(0, 0, side, 118, c["surface"])
    c.text(s.name, 36, 58, 28, c["ink"], "bold", max_width=side - 72)
    c.text(f"{hms(s.at)} of {hms(s.total)}" if s.running else f"{hms(s.at)} ridden", 36, 90, 20, c["ink2"])
    c.box(0, 117, side, 1.5, c["line"])

    x, right, foot = side + 64, c.w - 56, c.h - 74
    devices(c, s, right, 56, align_right=True)
    c.text(_headline(s), x, 60, 30, c["ink2"], "bold")
    if s.block is not None:
        c.number(_left(s), x - 6, 226, 190, _ending(c, s))
        c.text("paused" if s.paused else "to go", x + c.number_width(_left(s), 190) + 16, 226, 30, c["ink3"])
        gone = (s.at - s.block.start) / max(1, s.block.seconds)
        c.box(x, 262, right - x, 14, c["track"], 7)
        c.box(x, 262, max(14, (right - x) * gone), 14, zone_color(c, s.block.to_w, s.ftp), 7)
    else:
        c.number(hms(s.at), x - 6, 226, 190, c["ink"])

    y = 440.0
    label = off_target(c, s)
    c.text("Power", x, 330, 22, c["ink2"])
    wide = c.number(whole(s.view.shown.power_w), x - 3, y, 132, c["ink"])
    if s.target_w is not None:
        c.text("/", x + wide + 18, y, 96, c["ink3"], "regular")
        c.number(whole(s.target_w), x + wide + 66, y, 96, c["ink3"])
        c.dot(x + c.width("Power", 22) + 24, 323, 6, label[1])
        c.text(label[0], x + c.width("Power", 22) + 38, 330, 22, c["ink"], "bold")
    column = (right - x) * 0.27
    metric(c, "Cadence", whole(s.view.shown.cadence_rpm), "rpm", right - column, y, 84)
    metric(c, "Heart rate", whole(s.view.shown.heart_rate_bpm), "bpm", right - 2 * column + 20, y, 84)

    controls = foot - 58
    top, height = 500.0, controls - 62 - 500.0
    if s.block is not None:
        start, end = s.block.start, s.block.end
        if end - start > 600:  # a long step scrolls, a short one is shown whole
            start = max(start, min(end - 600, s.at - 400))
            end = start + 600
    else:
        start, end = max(0.0, s.at - 300), max(300.0, s.at)
    chart(c, s, x + 44, top, right - x - 44, height, start, end, bg=c["bg"], zones=False, axes=True, line=3.5)
    bx = x
    if s.running:
        c.button("Resume" if s.paused else "Pause", bx, controls, 170, 54, act.pause, "space", primary=True)
        bx += 186
    c.button("Easier", bx, controls, 124, 54, lambda: act.nudge(False))
    c.text(nudge_label(s), bx + 184, controls + 30, 26, c["ink"], "bold", "c")
    c.text(nudge_name(s), bx + 184, controls + 50, 15, c["ink3"], align="c")
    c.button("Harder", bx + 244, controls, 124, 54, lambda: act.nudge(True))
    c.button("ERG", right - 294, controls, 110, 54, act.erg, "e")
    c.button("Resistance", right - 172, controls, 172, 54, act.resistance, "r")


def _step_list(c: Canvas, s: State, side: float) -> None:
    """Every step in order; the current one is open and stays in the same place while the list moves past it."""
    row, open_h, anchor = 58.0, 132.0, 290.0
    y = anchor - s.index * row
    for i, b in enumerate(s.blocks):
        height = open_h if i == s.index else row
        if y + height > 118 and y < c.h:
            _step_row(c, s, b, i, y, height, side)
        y += height


def _step_row(c: Canvas, s: State, b: Block, i: int, y: float, height: float, side: float) -> None:
    hue = zone_color(c, b.to_w, s.ftp)
    if i == s.index:
        c.box(16, y + 4, side - 32, height - 8, c["raised"], 14)
        c.box(36, y + 26, 8, height - 52, hue, 4)
        c.text(b.title or "Step", 62, y + 42, 20, c["ink2"], max_width=side - 200)
        c.number(b.target, 62, y + 92, 44, c["ink"])
        c.text(hms(b.seconds), side - 40, y + 42, 20, c["ink2"], align="r")
        return
    past = i < s.index
    c.box(36, y + 14, 8, row_h := height - 28, mix(c["surface"], hue, 0.4 if past else 1), 4)
    ink = c["ink3"] if past else c["ink"]
    c.text(b.target, 62, y + 14 + row_h / 2 + 8, 23, ink, "bold")
    ridden = [s.history[t] for t in range(int(b.start) + 5, int(b.end)) if t in s.history] if past else []
    if ridden:  # what was done, once it is done
        c.text(f"rode {sum(ridden) / len(ridden):.0f} W", side - 116, y + 14 + row_h / 2 + 8, 19, c["ink3"], align="r")
    elif not past:
        c.text(b.title, side - 116, y + 14 + row_h / 2 + 8, 19, c["ink3"], align="r", max_width=140)
    c.text(hms(b.seconds), side - 40, y + 14 + row_h / 2 + 8, 21, ink, align="r")


def _manual_side(c: Canvas, s: State, side: float, act) -> None:  # type: ignore[no-untyped-def]
    c.text("Hold a power", 36, 170, 22, c["ink2"])
    for i, share in enumerate((0.5, 0.65, 0.75, 0.9, 1.0, 1.15)):
        watts = round(s.ftp * share / 5) * 5
        c.button(f"{watts} W", 36 + (i % 2) * 188, 190 + (i // 2) * 70, 176, 58, lambda w=watts: act.set(Erg(w)),
                 primary=s.mode == Erg(watts))
    c.button("Other watts", 36, 400, 364, 58, act.erg, "e")
    c.text("Set a resistance", 36, 520, 22, c["ink2"])
    for i, percent in enumerate((10, 20, 30, 40)):
        c.button(f"{percent}%", 36 + i * 94, 540, 82, 58, lambda p=percent: act.set(Resistance(p)),
                 primary=s.mode == Resistance(percent))
    c.button("Other resistance", 36, 610, 364, 58, act.resistance, "r")


VARIANTS = {"A": ("Focus", variant_a), "B": ("Timeline", variant_b), "C": ("Coach", variant_c)}
