"""The power chart: the workout's targets, the power ridden and where the rider is, as data to draw.

Pure: no screen here. The TUI draws a `Chart`.
"""

import math
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Block:
    """A target from `start_s` to `end_s`, moving evenly from `start_w` to `end_w` (the same for a steady step)."""

    start_s: float
    end_s: float
    start_w: float
    end_w: float


@dataclass(frozen=True)
class Chart:
    x_min: float  # seconds: of the workout clock in a workout, since the app started otherwise
    x_max: float
    target: tuple[Block, ...]  # at the intensity; a free-ride step has none
    power: tuple[tuple[float, float | None], ...]  # (second, watts): the power shown, averaged; None without power
    now: int | None  # the workout clock, in whole seconds; None outside a workout
    y_max: float


HEADROOM = 1.2  # the y axis goes this far over the highest target or power
MIN_PEAK_W = 100  # the y axis goes at least this far, with headroom, even with no power
ROLLING_S = 600  # without a workout, the chart shows the last 10 minutes
MAX_X_TICKS = 8
TICK_EVERY_S = (10, 30, 60, 120, 300, 600, 900, 1800, 3600)  # the x axis ticks on the first that fits


def y_max(peak_w: float) -> float:
    return max(peak_w, MIN_PEAK_W) * HEADROOM


class PowerWindow:
    """The power shown over the last `window_s` seconds."""

    def __init__(self, window_s: float) -> None:
        self._window_s = window_s
        self._power: deque[tuple[float, float]] = deque()  # (at, watts)

    def record(self, at: float, power_w: float) -> None:
        self._power.append((at, power_w))

    def average(self, at: float) -> float | None:
        """None when no power came in over the window."""
        while self._power and self._power[0][0] <= at - self._window_s:
            self._power.popleft()
        if not self._power:
            return None
        return sum(watts for _, watts in self._power) / len(self._power)


class PowerLine:
    """One point per whole second of a clock: the power shown, averaged, as each second passes.

    With `keep_s`, only the points of the last `keep_s` seconds are kept, and the peak is theirs."""

    def __init__(self, keep_s: int | None = None) -> None:
        self._keep_s = keep_s
        self._points: deque[tuple[float, float | None]] = deque()
        self._next_s = 1
        self._shown: tuple[tuple[float, float | None], ...] = ()  # the points, rebuilt only when one is added
        self.peak_w = 0.0  # the highest point

    def follow(self, clock_s: float, average_w: float | None) -> None:
        """`clock_s` is where the clock is now; each whole second it has passed gets a point of `average_w`."""
        if self._next_s > clock_s:
            return
        while self._next_s <= clock_s:
            self._points.append((self._next_s, average_w))
            self._next_s += 1
        if self._keep_s is None:
            if average_w is not None:
                self.peak_w = max(self.peak_w, average_w)
        else:
            while self._points[0][0] < self._next_s - 1 - self._keep_s:
                self._points.popleft()
            self.peak_w = max((watts for _, watts in self._points if watts is not None), default=0.0)
        self._shown = tuple(self._points)

    @property
    def points(self) -> tuple[tuple[float, float | None], ...]:
        return self._shown


@dataclass(frozen=True)
class Bar:
    x: float  # its middle
    width: float
    watts: float


type Line = tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Drawing:
    """A chart at a screen's resolution: what is drawn, and no more points than it has columns."""

    x_min: float
    x_max: float
    y_max: float
    bars: tuple[Bar, ...]  # the targets
    lines: tuple[Line, ...]  # the power, broken where none came in
    now: int | None
    x_ticks: tuple[float, ...]  # in seconds, on round minutes

    def target_w_at(self, x: float) -> float | None:
        """The height of the bar drawn at `x`, the later one where two meet, as it is drawn over the other; None where
        there is none."""
        return next((bar.watts for bar in reversed(self.bars) if abs(x - bar.x) <= bar.width / 2), None)


def drawing(chart: Chart, columns: int) -> Drawing:
    """`chart` drawn `columns` characters wide: a ramp as a staircase of a bar per column, and the power averaged
    over each half column, as a braille character is two dots wide."""
    column_s = (chart.x_max - chart.x_min) / columns
    bars: list[Bar] = []
    for block in chart.target:
        duration_s = block.end_s - block.start_s
        count = 1 if block.start_w == block.end_w else math.ceil(duration_s / max(column_s, 1))
        width = duration_s / count
        for index in range(count):
            middle = (index + 0.5) * width
            bars.append(
                Bar(block.start_s + middle, width, block.start_w + (block.end_w - block.start_w) * middle / duration_s)
            )
    lines = _lines(chart, column_s / 2)
    return Drawing(chart.x_min, chart.x_max, chart.y_max, tuple(bars), lines, chart.now, _x_ticks(chart))


def _x_ticks(chart: Chart) -> tuple[float, ...]:
    every_s = next(
        (every for every in TICK_EVERY_S if (chart.x_max - chart.x_min) / every < MAX_X_TICKS), TICK_EVERY_S[-1]
    )
    first = math.ceil(chart.x_min / every_s) * every_s
    return tuple(range(first, math.floor(chart.x_max) + 1, every_s))


def _lines(chart: Chart, point_s: float) -> tuple[Line, ...]:
    if point_s <= 1:
        points = list(chart.power)
    else:
        columns: dict[int, list[float | None]] = {}
        for second, watts in chart.power:
            columns.setdefault(int((second - chart.x_min) / point_s), []).append(watts)
        points = []
        for column, watts_in in columns.items():
            present = [watts for watts in watts_in if watts is not None]
            middle = chart.x_min + (column + 0.5) * point_s
            points.append((middle, sum(present) / len(present) if present else None))
    lines: list[Line] = []
    line: list[tuple[float, float]] = []
    for x, watts in points:
        if watts is None:
            if line:
                lines.append(tuple(line))
            line = []
        else:
            line.append((x, watts))
    if line:
        lines.append(tuple(line))
    return tuple(lines)
