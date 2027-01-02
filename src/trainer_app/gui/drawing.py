"""Draws the ride screen: where everything goes, and the colours. What it says comes from `screen.py`."""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

import pygame

from trainer_app.devices.link import Status
from trainer_app.gui.canvas import BOLD, Canvas, mix
from trainer_app.gui.dialogs import DevicePicker, Dialog, QuitQuestion, TargetEntry
from trainer_app.gui.picker import Pick, Row
from trainer_app.gui.screen import (
    GAUGE_END,
    Action,
    Button,
    DeviceLine,
    Gauge,
    Left,
    Metric,
    Role,
    Screen,
    Stepper,
    Words,
    screen,
)
from trainer_app.gui.strip import power_lines, span_s, top_w
from trainer_app.riding.readings import Source
from trainer_app.riding.ride_control import IN_TARGET_MARGIN, Notice, View
from trainer_app.riding.scaled_workout import StepView, WorkoutView
from trainer_app.workouts.power_zone import Zone

BACKGROUND = pygame.Color("#0E1116")
SURFACE = pygame.Color("#171C24")
RAISED = pygame.Color("#242B36")
TRACK = pygame.Color("#222935")
INK = pygame.Color("#F3F5F8")
SOFT = pygame.Color("#A9B3C1")
FAINT = pygame.Color("#7F8A9A")
NO_ZONE = pygame.Color("#55657A")  # the blocks without an FTP
COLORS = {
    Role.INK: INK,
    Role.MUTED: FAINT,
    Role.GOOD: pygame.Color("#3ECF8E"),
    Role.WARNING: pygame.Color("#F5B83D"),
    Role.ERROR: pygame.Color("#F0616D"),
}
ZONES = {
    Zone.Z1: pygame.Color("#76839A"),
    Zone.Z2: pygame.Color("#3D8BFD"),
    Zone.Z3: pygame.Color("#2BB57A"),
    Zone.Z4: pygame.Color("#F2D04B"),
    Zone.Z5: pygame.Color("#EE6C2D"),
    Zone.Z6: pygame.Color("#D92C55"),
    Zone.Z7: pygame.Color("#A764E8"),
}

MARGIN = 56.0
BUTTON_HEIGHT = 54.0
BUTTON_WIDTHS = {
    Action.PAUSE: 180.0,
    Action.ERG: 110.0,
    Action.RESISTANCE: 172.0,
    Action.POWER_MATCH: 200.0,
    Action.FULL_SCREEN: 172.0,
}
STEPPER_WIDTH = 232.0
STEP_WIDTH = 60.0  # of each of its arrows
STRIP_HEIGHT = 100.0
DEVICE_WIDTH = 210.0
ARC_DEGREES = 125.0  # the gauge's arc runs this far either way from twelve o'clock
ARC_WIDTH = 26.0
BAND_DEGREES = IN_TARGET_MARGIN / GAUGE_END * ARC_DEGREES  # in target
MARK_LENGTH = 62.0  # of the lines across the arc at the ends of the band
MARK_WIDTH = 5.0
STRIP_OVERSIZE = 2
HEADING_HEIGHT = 44.0  # in the device picker
ROW_HEIGHT = 54.0


@dataclass(frozen=True)
class Frame:
    """All there is to see. Two equal frames look the same, so the second need not be drawn."""

    said: Screen
    view: View = field(compare=False)  # for the strip, which is told apart by the next two
    points: int  # in the power history
    now_px: int  # where the strip's line at now is
    size: tuple[int, int]
    over: Action | Pick | None  # what the mouse is over
    notices: tuple[Notice, ...]
    disconnecting: bool
    dialog: Dialog | None

    @classmethod
    def of(
        cls,
        view: View,
        statuses: Mapping[Source, Status],
        size: tuple[int, int],
        over: Action | Pick | None = None,
        notices: tuple[Notice, ...] = (),
        disconnecting: bool = False,
        dialog: Dialog | None = None,
    ) -> Frame:
        now_px = int(view.elapsed_s / span_s(view.elapsed_s, view.workout) * size[0])
        said = screen(view, statuses)
        return cls(said, view, len(view.power_history), now_px, size, over, notices, disconnecting, dialog)


class Drawing:
    """Keeps what is slow to draw from one frame to the next."""

    def __init__(self) -> None:
        self._canvas = Canvas()
        # The last of each, after what it depends on.
        self._arc_drawn: tuple[tuple[object, ...], pygame.Surface] | None = None
        self._blocks: tuple[tuple[object, ...], pygame.Surface] | None = None
        self._strip: tuple[tuple[object, ...], pygame.Surface] | None = None
        self._scrolled = 0.0  # how far down the device picker is
        self.pressable: dict[Action | Pick, pygame.Rect] = {}  # in pixels, as last drawn

    def draw(self, surface: pygame.Surface, frame: Frame) -> None:
        c = self._canvas
        c.start(surface)
        surface.fill(BACKGROUND)
        self.pressable = {}
        controls_y = c.h - 40 - BUTTON_HEIGHT
        strip_y = controls_y - 24 - STRIP_HEIGHT
        radius = min((strip_y - 110) * 0.55, (c.w - 960) / 2)
        middle_x, middle_y = c.w / 2, 96 + (strip_y - 96) * 0.53
        side_width = middle_x - radius - ARC_WIDTH - MARGIN - 30

        self._gauge(frame.said.gauge, middle_x, middle_y, radius)
        devices_width = len(frame.said.devices) * DEVICE_WIDTH
        c.text(frame.said.name, MARGIN, 62, 26, INK, BOLD, max_width=min(520, c.w - 2 * MARGIN - devices_width - 30))
        self._devices(frame.said.devices, c.w - MARGIN - devices_width, frame.over)
        self._left(frame.said.left, frame.said.how_to_go_on, middle_y, side_width)
        for metric, y in zip(frame.said.right, (-6, 130), strict=True):
            self._metric(metric, c.w - MARGIN, middle_y + y)
        c.text(frame.said.ridden, MARGIN, strip_y - 24, 20, SOFT)
        self._draw_strip(frame.view, MARGIN, strip_y, c.w - 2 * MARGIN)
        self._controls(frame.said, controls_y, frame.over)
        if frame.dialog is not None:
            self.pressable = {}  # nothing behind a dialog
            self._veil()
            self._dialog(frame.dialog, frame.over)
        self._notices(frame.notices)
        if frame.disconnecting:
            self._disconnecting()

    # The gauge.

    def _gauge(self, gauge: Gauge, x: float, y: float, radius: float) -> None:
        c = self._canvas
        self._arc(gauge, x, y, radius)
        if gauge.target is not None:
            c.text("Target", x, y - radius * 0.66, 20, SOFT, align="centre")
            c.number(gauge.target, x, y - radius * 0.66 + 44, 46, INK, "centre")
        c.number(gauge.power, x, y + radius * 0.17, radius * 0.7, INK, "centre")
        c.text("watts", x, y + radius * 0.3, 24, FAINT, align="centre")
        self._words(gauge.words, x, y + radius * 0.5, 26, dot=gauge.target is not None)
        for metric, side in ((gauge.trainer, -1), (gauge.match, 1)):
            if metric is not None:
                left = x + side * 78
                c.text(metric.label, left, y + radius * 0.74, 17, FAINT, align="centre")
                value = Words(f"{metric.value.text} {metric.unit}".rstrip(), metric.value.role)
                self._words(value, left, y + radius * 0.74 + 28, 24, dot=value.role is not Role.INK)

    def _words(self, words: Words, x: float, y: float, size: float, dot: bool) -> None:
        """Centred on `x`, after a dot in their colour; the words themselves stay easy to read."""
        c = self._canvas
        width = c.width(words.text, size, BOLD)
        if dot:
            c.dot(x - width / 2 - 6, y - size * 0.34, 7, COLORS[words.role])
            x += 13
        c.text(words.text, x, y, size, INK, BOLD, "centre")

    def _arc(self, gauge: Gauge, x: float, y: float, radius: float) -> None:
        c = self._canvas
        half = c.px(radius + ARC_WIDTH)
        corner = (c.px(x) - half, c.px(y) - half)
        c.surface.blit(self._ring(TRACK, half, band=gauge.target is not None), corner)
        for role in (Role.GOOD, Role.WARNING):  # drawn ahead, so that leaving the target is not slow the first time
            self._ring(COLORS[role], half)
        degrees = 0.0
        if gauge.needle is not None:
            degrees = round(gauge.needle * ARC_DEGREES * 4) / 4  # finer than can be seen, and often the same as before
            c.surface.blit(self._ridden_arc(COLORS[gauge.words.role], half, degrees), corner)
        if gauge.target is not None:
            marks = self._band_marks(c.px(radius))
            c.surface.blit(marks, (c.px(x) - marks.get_width() // 2, c.px(y) - c.px(radius) - c.px(MARK_LENGTH)))
        if gauge.needle is None:
            return
        tip_x, tip_y = _on_circle(0, radius, degrees)
        c.dot(x + tip_x, y + tip_y, 21, BACKGROUND)
        c.dot(x + tip_x, y + tip_y, 16, INK)

    def _band_marks(self, radius: int) -> pygame.Surface:
        """A line across the arc at each end of the band, so that it can be seen on the ridden arc too.

        On a clear image, centred, that begins `MARK_LENGTH` above the top of a circle of `radius`, in pixels.
        """
        c = self._canvas

        def __draw() -> pygame.Surface:
            over = 4
            above, reach = c.px(MARK_LENGTH), c.px(MARK_LENGTH) / 2
            _, lowest = _on_circle(0, radius - reach, BAND_DEGREES)
            half, height = math.ceil(_on_circle(0, radius + reach, BAND_DEGREES)[0]) + above, above + radius + lowest
            big = pygame.Surface((2 * half * over, math.ceil(height + above) * over), pygame.SRCALPHA)
            big.fill((INK.r, INK.g, INK.b, 0))
            thick = max(1.0, MARK_WIDTH * c.unit_px) / 2
            for side in (-1, 1):
                ends = [_on_circle(0, radius + out, BAND_DEGREES * side) for out in (-reach, reach)]
                turn = math.radians(BAND_DEGREES * side)
                across = (math.cos(turn) * thick, math.sin(turn) * thick)
                corners = [
                    (px + s * across[0], py + s * across[1])
                    for (px, py), s in ((ends[0], -1), (ends[0], 1), (ends[1], 1), (ends[1], -1))
                ]
                pygame.draw.polygon(
                    big, INK, [((px + half) * over, (py + radius + above) * over) for px, py in corners]
                )
            return pygame.transform.smoothscale_by(big, 1 / over)

        return c.kept(("band marks", radius), __draw)

    def _ring(self, color: pygame.Color, half: int, band: bool = False) -> pygame.Surface:
        """The whole arc, with round ends, on a clear square of twice `half`; `band` marks what is in target."""
        c = self._canvas

        def __draw() -> pygame.Surface:
            over = 2
            middle, width = half * over, ARC_WIDTH * c.unit_px * over
            radius = middle - width
            big = pygame.Surface((2 * middle, 2 * middle), pygame.SRCALPHA)
            big.fill((color.r, color.g, color.b, 0))

            clear = (color.r, color.g, color.b, 0)
            pygame.draw.circle(big, color, (middle, middle), radius + width / 2)
            if band:
                wedge = [_on_circle(middle, 2 * middle, BAND_DEGREES * side) for side in (-1, 1)]
                pygame.draw.polygon(big, mix(TRACK, COLORS[Role.GOOD], 0.45), [(middle, middle), *wedge])
                around = pygame.Surface(big.get_size(), pygame.SRCALPHA)  # the wedge reaches beyond the circle
                pygame.draw.circle(around, "white", (middle, middle), radius + width / 2)
                big.blit(around, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            pygame.draw.circle(big, clear, (middle, middle), radius - width / 2)
            below = [_on_circle(middle, 2 * middle, at) for at in (ARC_DEGREES, 180, -ARC_DEGREES)]
            pygame.draw.polygon(big, clear, [(middle, middle), *below])
            for end in (-ARC_DEGREES, ARC_DEGREES):
                pygame.draw.circle(big, color, _on_circle(middle, radius, end), width / 2)
            ring = pygame.transform.smoothscale(big, (2 * half, 2 * half))
            if color == TRACK:  # mostly clear, which this makes free to draw; the others are copied, which it slows
                ring.set_alpha(255, pygame.RLEACCEL)
            return ring

        return c.kept(("ring", half, tuple(color), band), __draw)

    def _ridden_arc(self, color: pygame.Color, half: int, degrees: float) -> pygame.Surface:
        """The arc up to the needle: the part beyond is rubbed out, and the needle hides the rough edge."""
        key = (tuple(color), half, degrees)
        if self._arc_drawn is None or self._arc_drawn[0] != key:
            arc = self._ring(color, half).copy()
            beyond = [_on_circle(half, 2 * half, degrees + (185 - degrees) * step / 8) for step in range(9)]
            pygame.draw.polygon(arc, (0, 0, 0, 0), [(half, half), *beyond])
            self._arc_drawn = (key, arc)
        return self._arc_drawn[1]

    # The sides and the top.

    def _left(self, left: Left, how_to_go_on: str, middle_y: float, width: float) -> None:
        c = self._canvas
        c.text(left.title, MARGIN, middle_y - 122, 30, SOFT, max_width=width)
        size = min(164.0, 164 * width / c.number_width(left.clock.text, 164))
        c.number(left.clock.text, MARGIN - 4, middle_y + 18, size, COLORS[left.clock.role])
        if how_to_go_on:  # filled in, so that a stopped clock is not missed
            words_width = min(width, c.width(how_to_go_on, 28, BOLD) + 40)
            c.box(MARGIN, middle_y + 36, words_width, 52, COLORS[Role.WARNING], 12)
            c.text(how_to_go_on, MARGIN + 20, middle_y + 72, 28, BACKGROUND, BOLD, max_width=words_width - 38)
        else:
            c.text(left.note, MARGIN, middle_y + 60, 24, FAINT)
        if left.next is not None:
            c.text("Next", MARGIN, middle_y + 128, 20, FAINT)
            c.text(left.next, MARGIN, middle_y + 160, 28, INK, BOLD, max_width=width)

    def _metric(self, metric: Metric, right: float, y: float) -> None:
        c = self._canvas
        c.text(metric.label, right, y - 89, 20, SOFT, align="right")
        unit = c.text(metric.unit, right, y, 34, FAINT, align="right")
        c.number(metric.value.text, right - unit - 8, y, 92, INK, "right")

    def _devices(self, devices: tuple[DeviceLine, ...], x: float, over: Action | Pick | None) -> None:
        c = self._canvas
        width = len(devices) * DEVICE_WIDTH
        self._press(Action.DEVICES, x - 6, 20, width + 12, 70)
        if over is Action.DEVICES:
            c.box(x - 6, 20, width + 12, 70, SURFACE, 12)
        for device in devices:
            color = COLORS[device.role]
            if device.role is Role.GOOD:
                c.dot(x + 12, 46, 6, color)
            else:
                c.ring(x + 12, 46, 7, color, BACKGROUND)
            room = DEVICE_WIDTH - 40
            if device.role is Role.ERROR:
                self._what_is_wrong(device, x + 28, room)
            else:
                c.text(device.label, x + 28, 52, 19, INK, BOLD, max_width=room)
                battery = c.width(device.battery, 17) + 10 if device.battery else 0
                used = c.text(device.detail, x + 28, 76, 17, FAINT, max_width=room - battery)
                c.text(device.battery, x + 38 + used, 76, 17, SOFT)
            x += DEVICE_WIDTH

    # The strip.

    def _what_is_wrong(self, device: DeviceLine, x: float, room: float) -> None:
        """Over as many lines as it takes, within reason: the rider has to read why."""
        c, y = self._canvas, 52.0
        for line in c.wrapped(device.label, 19, room, 2, BOLD):
            c.text(line, x, y, 19, INK, BOLD, max_width=room)
            y += 22
        for line in c.wrapped(device.detail, 17, room, 4):
            c.text(line, x, y, 17, INK, max_width=room)
            y += 20

    def _draw_strip(self, view: View, x: float, y: float, width: float) -> None:
        c = self._canvas
        rect = c.rect(x, y, width, STRIP_HEIGHT)
        span = span_s(view.elapsed_s, view.workout)
        intensity = None if view.workout is None else view.workout.intensity_percent
        key = (int(view.elapsed_s), len(view.power_history), intensity, rect.size)
        if self._strip is None or self._strip[0] != key:
            self._strip = (key, self._strip_image(view, rect.size, span))
        c.surface.blit(self._strip[1], rect)
        now_x = x + view.elapsed_s / span * width
        c.box(now_x - 1.25, y - 8, 2.5, STRIP_HEIGHT + 8, INK)
        c.dot(now_x, y - 8, 6, INK)

    def _strip_image(self, view: View, size: tuple[int, int], span: int) -> pygame.Surface:
        stroke_px = max(2, round(2 * self._canvas.unit_px))
        top = top_w(view.power_history, view.workout)
        scale = (size[1] - 2 * stroke_px) / top
        if view.workout is None:
            image = pygame.Surface(size)
            image.fill(BACKGROUND)
        else:
            image = self._blocks_image(view, view.workout, size, span, scale).copy()
        for line in power_lines(view.power_history, span, size[0]):
            points = [(x, size[1] - watts * scale) for x, watts in line]
            if len(points) == 1:
                points.append((points[0][0] + 1, points[0][1]))
            for row in range(stroke_px):
                pygame.draw.aalines(image, INK, False, [(x, y + row) for x, y in points])
        return image

    def _blocks_image(
        self, view: View, workout: WorkoutView, size: tuple[int, int], span: int, scale: float
    ) -> pygame.Surface:
        """The workout's steps. Slower to draw than the line, but they seldom change."""
        ridden = sum(step.end_s <= view.elapsed_s for step in workout.steps)
        key = (ridden, workout.intensity_percent, size, span, scale)
        if self._blocks is None or self._blocks[0] != key:
            width, height = size[0] * STRIP_OVERSIZE, size[1] * STRIP_OVERSIZE
            big = pygame.Surface((width, height))
            big.fill(BACKGROUND)
            for index, step in enumerate(workout.steps):
                if step.from_w is None or step.to_w is None:
                    continue
                left, right = step.start_s / span * width, step.end_s / span * width
                gap = min(STRIP_OVERSIZE / 2, (right - left) / 4)
                from_y, to_y = (height - watts * scale * STRIP_OVERSIZE for watts in (step.from_w, step.to_w))
                corners = [(left + gap, height), (left + gap, from_y), (right - gap, to_y), (right - gap, height)]
                pygame.draw.polygon(big, _block_color(step, ridden=index < ridden), corners)
            self._blocks = (key, pygame.transform.smoothscale(big, size))
        return self._blocks[1]

    # The controls.

    def _controls(self, said: Screen, y: float, over: Action | Pick | None) -> None:
        """Every button and pair keeps its place, whatever else comes and goes."""
        x = MARGIN
        for button in said.buttons:
            width = BUTTON_WIDTHS[button.action]
            if button.action is Action.FULL_SCREEN:  # the window's rather than the ride's
                self._button(button, self._canvas.w - MARGIN - width, y, width, over)
            else:
                self._button(button, x, y, width, over)
                x += width + 12
        for stepper in said.steppers:
            place = 0 if stepper.more is Action.MORE_POWER else 1
            self._stepper(stepper, x + 14 + place * (STEPPER_WIDTH + 22), y, over)

    def _button(self, button: Button, x: float, y: float, width: float, over: Action | Pick | None) -> None:
        c = self._canvas
        fill, ink = (INK, BACKGROUND) if button.filled else (RAISED, INK)
        c.box(x, y, width, BUTTON_HEIGHT, mix(fill, ink, 0.12 if over is button.action else 0), 12)
        size, gap = 22, 10
        room = c.width(button.label, size, BOLD) + gap + c.width(button.key, 18)
        left, baseline = x + (width - room) / 2, y + BUTTON_HEIGHT / 2
        used = c.text(button.label, left, baseline + size * 0.34, size, ink, BOLD)
        c.text(button.key, left + used + gap, baseline + 7, 18, mix(ink, fill, 0.35))
        self._press(button.action, x, y, width, BUTTON_HEIGHT)

    def _stepper(self, stepper: Stepper, x: float, y: float, over: Action | Pick | None) -> None:
        c = self._canvas
        for action, key, left in (
            (stepper.less, stepper.less_key, x),
            (stepper.more, stepper.more_key, x + STEPPER_WIDTH - STEP_WIDTH),
        ):
            c.box(left, y, STEP_WIDTH, BUTTON_HEIGHT, mix(RAISED, INK, 0.12 if over is action else 0), 12)
            c.arrow(left + STEP_WIDTH / 2, y + BUTTON_HEIGHT / 2, 26, INK, key)
            self._press(action, left, y, STEP_WIDTH, BUTTON_HEIGHT)
        c.text(stepper.value, x + STEPPER_WIDTH / 2, y + 30, 26, INK, BOLD, "centre")
        c.text(stepper.label, x + STEPPER_WIDTH / 2, y + 50, 15, FAINT, align="centre")

    def _press(self, action: Action | Pick, x: float, y: float, w: float, h: float) -> None:
        self.pressable[action] = self._canvas.rect(x, y, w, h)

    # In front of it all.

    def _notices(self, notices: tuple[Notice, ...]) -> None:
        c = self._canvas
        for row, notice in enumerate(notices):
            width = min(c.w - 2 * MARGIN, c.width(notice.text, 21) + 68)
            x, y = (c.w - width) / 2, 24 + row * 64
            c.box(x, y, width, 54, RAISED, 14)
            c.dot(x + 26, y + 27, 6, COLORS[Role.ERROR if notice.severity == "error" else Role.WARNING])
            c.text(notice.text, x + 44, y + 34, 21, INK, max_width=width - 64)

    def _veil(self) -> None:
        c = self._canvas

        def __draw() -> pygame.Surface:
            veil = pygame.Surface(c.surface.get_size())
            veil.set_alpha(170)
            return veil

        c.surface.blit(c.kept(("veil", c.surface.get_size()), __draw), (0, 0))

    def _disconnecting(self) -> None:
        c, words = self._canvas, "Disconnecting…"
        self._veil()
        width = c.width(words, 44, BOLD) + 96
        c.box((c.w - width) / 2, c.h / 2 - 68, width, 110, RAISED, 22)
        c.text(words, c.w / 2, c.h / 2, 44, INK, BOLD, "centre")

    def _dialog(self, dialog: Dialog, over: Action | Pick | None) -> None:
        match dialog:
            case TargetEntry():
                self._entry(dialog, over)
            case QuitQuestion():
                x, y = self._panel(dialog.title, "", 460, 190)
                self._answers("Stay", "Quit", x, y + 104, over)
            case DevicePicker():
                self._picker(dialog, over)

    def _panel(self, title: str, hint: str, width: float, height: float) -> tuple[float, float]:
        """In the middle. Returns its corner."""
        c = self._canvas
        x, y = (c.w - width) / 2, (c.h - height) / 2
        c.box(x, y, width, height, SURFACE, 22)
        c.text(title, x + 36, y + 58, 28, INK, BOLD)
        c.text(hint, x + width - 36, y + 58, 20, SOFT, align="right")
        return x, y

    def _answers(self, close: str, confirm: str, x: float, y: float, over: Action | Pick | None) -> None:
        self._button(Button(Action.CLOSE, close, "esc"), x + 36, y, 186, over)
        self._button(Button(Action.CONFIRM, confirm, "enter", filled=True), x + 238, y, 186, over)

    def _entry(self, entry: TargetEntry, over: Action | Pick | None) -> None:
        c = self._canvas
        x, y = self._panel(entry.title, entry.hint, 460, 320)
        c.box(x + 36, y + 84, 388, 120, BACKGROUND, 14)
        width = c.number(entry.typed, x + 60, y + 174, 88, INK) if entry.typed else 0
        c.box(x + 64 + width, y + 108, 3, 72, INK)  # where the next digit goes
        c.text(entry.unit, x + 400, y + 172, 40, FAINT, align="right")
        self._answers("Cancel", "Set", x, y + 234, over)

    def _picker(self, picker: DevicePicker, over: Action | Pick | None) -> None:
        """Scrolled no further than the highlight, and the heading above it, need."""
        c = self._canvas
        around, width = 176.0, 640.0  # its title and its button take the height around the list
        places: list[tuple[Pick, Row, float]] = []  # and how far down the list each is
        headings: list[tuple[str, float]] = []
        length = 0.0
        for section in picker.sections:
            headings.append((section.label, length))
            length += HEADING_HEIGHT
            for row in section.rows:
                places.append((Pick(section.source, row.device), row, length))
                length += ROW_HEIGHT
        height = min(length, c.h - 80 - around)
        x, y = self._panel("Devices", "Searching…", width, height + around)
        top = y + 84
        lit = next(down for pick, _, down in places if pick == picker.highlighted)
        lowest = lit + ROW_HEIGHT - height
        self._scrolled = max(0.0, lowest, min(self._scrolled, lit - HEADING_HEIGHT, length - height))
        window = c.rect(x, top, width, height)
        c.surface.set_clip(window)
        for label, down in headings:
            c.text(label, x + 36, top + down - self._scrolled + 30, 19, SOFT)
        for pick, row, down in places:
            row_y = top + down - self._scrolled
            place = c.rect(x + 20, row_y, width - 40, ROW_HEIGHT - 4).clip(window)
            if place.h:
                self._picker_row(row, x + 20, row_y, width - 40, lit=down == lit, over=pick == over)
                self.pressable[pick] = place
        c.surface.set_clip(None)
        done = Button(Action.CLOSE, "Done", "esc", filled=True)
        self._button(done, x + width - 176, top + height + 20, 140, over)

    def _picker_row(self, row: Row, x: float, y: float, width: float, lit: bool, over: bool) -> None:
        c = self._canvas
        fill = RAISED if lit else mix(SURFACE, RAISED, 0.5 if over else 0)
        c.box(x, y, width, ROW_HEIGHT - 4, fill, 12)
        c.ring(x + 26, y + 25, 9, INK if row.chosen else FAINT, fill)
        if row.chosen:
            c.dot(x + 26, y + 25, 5, INK)
        name = "None" if row.device is None else row.device.name
        c.text(name, x + 52, y + 33, 23, INK, max_width=width - 270)
        c.text(row.note, x + width - 20, y + 32, 18, SOFT, align="right")


def _on_circle(middle: float, radius: float, degrees: float) -> tuple[float, float]:
    """`degrees` clockwise from twelve o'clock."""
    angle = math.radians(degrees - 90)
    return middle + math.cos(angle) * radius, middle + math.sin(angle) * radius


def _block_color(step: StepView, ridden: bool) -> pygame.Color:
    return mix(BACKGROUND, NO_ZONE if step.zone is None else ZONES[step.zone], 0.34 if ridden else 0.62)
