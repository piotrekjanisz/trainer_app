"""PROTOTYPE: the pygame prototype's Canvas on Dear PyGui's draw list: same logical units (the window is at least
1600 x 900 of them), palette and method names, but drawn by the GPU, which smooths the edges.

Every frame's items are made afresh in a new layer, except those in `kept`, which stay until their key changes."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import dearpygui.dearpygui as dpg

FONTS = Path(__file__).parent.parent / "prototype_gui" / "fonts"
WEIGHTS = {"regular": "Barlow-Regular", "medium": "Barlow-Medium", "bold": "Barlow-SemiBold",
           "num": "BarlowSemiCondensed-SemiBold"}
MEASURE = 200  # the size texts are measured at; every size is drawn from the same font, still sharp
LINE = 1.2  # Dear PyGui sizes Barlow by its line height, ascent and descent together; pygame by the em

type RGBA = tuple[int, int, int, int]
type Color = str | RGBA
type Point = tuple[float, float]

DARK: dict[str, str] = {
    "bg": "#0E1116", "surface": "#171C24", "raised": "#242B36", "line": "#28303B",
    "ink": "#F3F5F8", "ink2": "#A9B3C1", "ink3": "#7F8A9A", "track": "#222935",
    "good": "#3ECF8E", "warn": "#F5B83D", "bad": "#F0616D",
}
ZONES = ["#76839A", "#3D8BFD", "#2BB57A", "#F2D04B", "#EE6C2D", "#D92C55", "#A764E8"]
CLEAR: RGBA = (0, 0, 0, 0)


def rgba(color: Color) -> RGBA:
    if isinstance(color, tuple):
        return color
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16), 255


def mix(a: Color, b: Color, t: float) -> RGBA:
    red, green, blue = (round(x + (y - x) * t) for x, y in zip(rgba(a)[:3], rgba(b)[:3], strict=True))
    return red, green, blue, 255


class Canvas:
    def __init__(self) -> None:
        with dpg.font_registry():
            self._fonts = {weight: dpg.add_font(str(FONTS / f"{name}.ttf"), MEASURE)
                           for weight, name in WEIGHTS.items()}
        self._root = dpg.add_viewport_drawlist(front=False)
        self._layer = self._parent = dpg.add_draw_layer(parent=self._root)
        self._kept: dict[str, tuple[object, int | str]] = {}
        self._widths: dict[tuple[str, str], float] = {}
        self.hits: list[tuple[float, float, float, float, Callable[[], object]]] = []

    def __getitem__(self, name: str) -> RGBA:
        return rgba(DARK[name])

    def begin(self) -> None:
        width, height = dpg.get_viewport_client_width(), dpg.get_viewport_client_height()
        self.u = max(0.2, min(width / 1600, height / 900))
        self.w, self.h = width / self.u, height / self.u
        x, y = dpg.get_mouse_pos(local=False)
        self.mouse = (x / self.u, y / self.u)
        self.hits = []
        dpg.delete_item(self._layer)
        self._layer = self._parent = dpg.add_draw_layer(parent=self._root)

    def px(self, value: float) -> int:
        return round(value * self.u)

    @contextmanager
    def kept(self, name: str, key: object) -> Iterator[bool]:
        """Items that stay on screen, under everything drawn afresh. Yields whether they have to be drawn again."""
        key = (key, self.w, self.h, self.u)
        old = self._kept.get(name)
        if old is not None and old[0] == key:
            yield False
            return
        if old is not None:
            dpg.delete_item(old[1])
        layer = dpg.add_draw_layer(parent=self._root, before=self._layer)
        self._kept[name], self._parent = (key, layer), layer
        try:
            yield True
        finally:
            self._parent = self._layer

    # --- text: y is the baseline ---

    def width(self, text: str, size: float, weight: str = "medium") -> float:
        if (text, weight) not in self._widths:
            if len(self._widths) > 3000:
                self._widths.clear()
            self._widths[text, weight] = dpg.get_text_size(text, font=self._fonts[weight])[0] / MEASURE * LINE
        return self._widths[text, weight] * size

    def text(self, text: str, x: float, y: float, size: float, color: Color, weight: str = "medium",
             align: str = "l", max_width: float = 0) -> float:
        if max_width:
            while len(text) > 2 and self.width(text, size, weight) > max_width:
                text = text.rstrip("…")[:-1].rstrip() + "…"
        width = self.width(text, size, weight)
        if text:
            left = x - {"l": 0, "c": width / 2, "r": width}[align]
            item = dpg.draw_text((self.px(left), self.px(y) - self.px(size)), text, color=rgba(color),
                                 size=size * LINE * self.u, parent=self._parent)
            dpg.bind_item_font(item, self._fonts[weight])
        return width

    def number(self, text: str, x: float, y: float, size: float, color: Color, align: str = "l",
               weight: str = "num") -> float:
        """Digits all as wide as each other, so a changing number stays put."""
        widths = self._cells(text, size, weight)
        total = sum(widths)
        left = x - {"l": 0, "c": total / 2, "r": total}[align]
        for char, width in zip(text, widths, strict=True):
            self.text(char, left + width / 2, y, size, color, weight, "c")
            left += width
        return total

    def _cells(self, text: str, size: float, weight: str) -> list[float]:
        cell = max(self.width(d, size, weight) for d in "0123456789") * 0.97
        return [cell if c.isdigit() else self.width(c, size, weight) * (0.8 if c == ":" else 1) for c in text]

    def number_width(self, text: str, size: float, weight: str = "num") -> float:
        return sum(self._cells(text, size, weight))

    # --- shapes ---

    def box(self, x: float, y: float, w: float, h: float, color: Color, r: float = 0) -> None:
        left, top = self.px(x), self.px(y)
        right, bottom = max(left + 1, self.px(x + w)), max(top + 1, self.px(y + h))
        dpg.draw_rectangle((left, top), (right, bottom), color=CLEAR, fill=rgba(color),
                           rounding=min(r * self.u, (right - left) / 2, (bottom - top) / 2), parent=self._parent)

    def dot(self, x: float, y: float, r: float, color: Color) -> None:
        dpg.draw_circle((x * self.u, y * self.u), r * self.u, color=CLEAR, fill=rgba(color), segments=48,
                        parent=self._parent)

    def ring(self, x: float, y: float, r: float, color: Color) -> None:
        """A hollow dot."""
        dpg.draw_circle((x * self.u, y * self.u), r * 0.8 * self.u, color=rgba(color), thickness=r * 0.4 * self.u,
                        segments=48, parent=self._parent)

    def line(self, points: list[Point], width: float, color: Color) -> None:
        if len(points) > 1:
            dpg.draw_polyline([(x * self.u, y * self.u) for x, y in points], color=rgba(color),
                              thickness=width * self.u, parent=self._parent)

    def slope(self, left: float, right: float, from_y: float, to_y: float, bottom: float, color: Color) -> None:
        """A bar with a sloping top. Its sides are on whole pixels, so they are sharp."""
        x0, x1, y1 = self.px(left), self.px(right), self.px(bottom)
        x1 = max(x0 + 1, x1)
        dpg.draw_quad((x0, y1), (x0, from_y * self.u), (x1, to_y * self.u), (x1, y1), color=CLEAR, fill=rgba(color),
                      parent=self._parent)

    # --- controls ---

    def hover(self, x: float, y: float, w: float, h: float) -> bool:
        return x <= self.mouse[0] < x + w and y <= self.mouse[1] < y + h

    def click(self, x: float, y: float, w: float, h: float, action: Callable[[], object]) -> None:
        self.hits.append((x, y, w, h, action))

    def press(self) -> None:
        for x, y, w, h, action in reversed(self.hits):  # what was drawn last is on top
            if self.hover(x, y, w, h):
                action()
                return

    def button(self, label: str, x: float, y: float, w: float, h: float, action: Callable[[], object],
               key: str = "", primary: bool = False, size: float = 22) -> None:
        over = self.hover(x, y, w, h)
        fill = self["ink"] if primary else self["raised"]
        self.box(x, y, w, h, mix(fill, self["bg"] if primary else self["ink"], 0.12 if over else 0), 12)
        ink = self["bg"] if primary else self["ink"]
        hint = self.width(key, size * 0.8) + 10 if key else 0
        left = x + (w - self.width(label, size, "bold") - hint) / 2
        self.text(label, left, y + h / 2 + size * 0.34, size, ink, "bold")
        if key:
            self.text(key, x + w - (left - x), y + h / 2 + size * 0.34, size * 0.8, mix(ink, fill, 0.35), align="r")
        self.click(x, y, w, h, action)
