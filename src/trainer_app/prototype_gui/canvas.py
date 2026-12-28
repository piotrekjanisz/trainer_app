"""PROTOTYPE: drawing helpers. Everything is in logical units (the window is always at least 1600 x 900 of them), so
the design scales with the window and the screen's DPI. Shapes are drawn oversized and scaled down, for smooth edges."""

from collections.abc import Callable
from pathlib import Path

import pygame

FONTS = Path(__file__).parent / "fonts"
WEIGHTS = {"regular": "Barlow-Regular", "medium": "Barlow-Medium", "bold": "Barlow-SemiBold",
           "num": "BarlowSemiCondensed-SemiBold"}

DARK = {
    "bg": "#0E1116", "surface": "#171C24", "raised": "#242B36", "line": "#28303B",
    "ink": "#F3F5F8", "ink2": "#A9B3C1", "ink3": "#7F8A9A", "track": "#222935",
    "good": "#3ECF8E", "warn": "#F5B83D", "bad": "#F0616D", "block": "#334357",
    "zones": ["#76839A", "#3D8BFD", "#2BB57A", "#F2D04B", "#EE6C2D", "#D92C55", "#A764E8"],
}
LIGHT = {
    "bg": "#F6F5F1", "surface": "#FFFFFF", "raised": "#E9E7E0", "line": "#DEDBD2",
    "ink": "#16191D", "ink2": "#4D555F", "ink3": "#6C747E", "track": "#E4E1D8",
    "good": "#0F7F52", "warn": "#A66300", "bad": "#C32F3D", "block": "#C3CBD5",
    "zones": ["#8A94A5", "#2F6FDB", "#1E9E68", "#E3B71C", "#DE5F16", "#B71F45", "#8A45CF"],
}

type Color = pygame.Color | str


def mix(a: Color, b: Color, t: float) -> pygame.Color:
    return pygame.Color(a).lerp(pygame.Color(b), max(0.0, min(1.0, t)))


class Canvas:
    def __init__(self) -> None:
        self.theme = DARK
        self._fonts: dict[tuple[str, int], pygame.font.Font] = {}
        self._cache: dict[object, pygame.Surface] = {}
        self.hits: list[tuple[pygame.Rect, Callable[[], object]]] = []

    def begin(self, surface: pygame.Surface) -> None:
        self.surface = surface
        width, height = surface.get_size()
        self.u = min(width / 1600, height / 900)
        self.w, self.h = width / self.u, height / self.u
        self.mouse = tuple(c / self.u for c in pygame.mouse.get_pos())
        self.hits = []
        surface.fill(self.theme["bg"])

    def px(self, value: float) -> int:
        return round(value * self.u)

    def __getitem__(self, name: str) -> str:
        return self.theme[name]  # type: ignore[return-value]

    def cached(self, key: object, draw: Callable[[], pygame.Surface]) -> pygame.Surface:
        if key not in self._cache:
            if len(self._cache) > 600:
                self._cache.clear()
            self._cache[key] = draw()
        return self._cache[key]

    # --- text: y is the baseline ---

    def _glyphs(self, text: str, size: float, color: Color, weight: str) -> tuple[pygame.Surface, int]:
        px = max(6, self.px(size))
        if (weight, px) not in self._fonts:
            self._fonts[weight, px] = pygame.font.Font(FONTS / f"{WEIGHTS[weight]}.ttf", px)
        font = self._fonts[weight, px]
        rgb = tuple(pygame.Color(color))
        image = self.cached(("text", text, px, rgb, weight), lambda: font.render(text, True, rgb))
        return image, font.get_ascent()

    def width(self, text: str, size: float, weight: str = "medium") -> float:
        return self._glyphs(text, size, "#000000", weight)[0].get_width() / self.u

    def text(self, text: str, x: float, y: float, size: float, color: Color, weight: str = "medium",
             align: str = "l", max_width: float = 0) -> float:
        if max_width:
            while len(text) > 2 and self.width(text, size, weight) > max_width:
                text = text.rstrip("…")[:-1].rstrip() + "…"
        image, ascent = self._glyphs(text, size, color, weight)
        width = image.get_width() / self.u
        left = x - {"l": 0, "c": width / 2, "r": width}[align]
        self.surface.blit(image, (self.px(left), self.px(y) - ascent))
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
        rect = pygame.Rect(self.px(x), self.px(y), max(1, self.px(x + w) - self.px(x)),
                           max(1, self.px(y + h) - self.px(y)))
        radius = min(self.px(r), rect.w // 2, rect.h // 2)
        if radius < 1:
            self.surface.fill(color, rect)
            return
        rgb = tuple(pygame.Color(color))[:3]

        def __corner() -> pygame.Surface:  # a disc; the box is its quarters and three rectangles
            big = pygame.Surface((radius * 8, radius * 8), pygame.SRCALPHA)
            big.fill((*rgb, 0))
            pygame.draw.circle(big, rgb, (radius * 4, radius * 4), radius * 4)
            return pygame.transform.smoothscale(big, (radius * 2, radius * 2))

        disc = self.cached(("disc", radius, rgb), __corner)
        for right in (0, 1):
            for bottom in (0, 1):
                self.surface.blit(disc, (rect.right - radius if right else rect.x,
                                         rect.bottom - radius if bottom else rect.y),
                                  (right * radius, bottom * radius, radius, radius))
        self.surface.fill(rgb, (rect.x + radius, rect.y, rect.w - 2 * radius, rect.h))
        self.surface.fill(rgb, (rect.x, rect.y + radius, radius, rect.h - 2 * radius))
        self.surface.fill(rgb, (rect.right - radius, rect.y + radius, radius, rect.h - 2 * radius))

    def dot(self, x: float, y: float, r: float, color: Color) -> None:
        self.box(x - r, y - r, 2 * r, 2 * r, color, r)

    def hollow_dot(self, x: float, y: float, r: float, color: Color, inside: Color) -> None:
        self.dot(x, y, r, color)
        self.dot(x, y, r * 0.6, inside)

    def smooth(self, key: object, x: float, y: float, w: float, h: float, bg: Color,
               draw: Callable[[pygame.Surface, float], None], over: int = 2) -> None:
        """An opaque area drawn at `over` times the size by `draw(surface, pixels per unit)`; redrawn when `key` changes."""
        size = (self.px(w), self.px(h))

        def __draw() -> pygame.Surface:
            big = pygame.Surface((size[0] * over, size[1] * over))
            big.fill(bg)
            draw(big, self.u * over)
            return pygame.transform.smoothscale(big, size)

        self.surface.blit(self.cached(("smooth", key, size, str(bg)), __draw), (self.px(x), self.px(y)))

    # --- controls ---

    def hover(self, x: float, y: float, w: float, h: float) -> bool:
        return bool(x <= self.mouse[0] < x + w and y <= self.mouse[1] < y + h)

    def click(self, x: float, y: float, w: float, h: float, action: Callable[[], object]) -> None:
        self.hits.append((pygame.Rect(self.px(x), self.px(y), self.px(w), self.px(h)), action))

    def button(self, label: str, x: float, y: float, w: float, h: float, action: Callable[[], object],
               key: str = "", primary: bool = False, size: float = 22) -> None:
        over = self.hover(x, y, w, h)
        fill: Color = self["ink"] if primary else self["raised"]
        self.box(x, y, w, h, mix(fill, self["bg"] if primary else self["ink"], 0.12 if over else 0), 12)
        ink = self["bg"] if primary else self["ink"]
        hint = self.width(key, size * 0.8) + 10 if key else 0
        left = x + (w - self.width(label, size, "bold") - hint) / 2
        self.text(label, left, y + h / 2 + size * 0.34, size, ink, "bold")
        if key:
            self.text(key, x + w - (left - x), y + h / 2 + size * 0.34, size * 0.8, mix(ink, fill, 0.35), align="r")
        self.click(x, y, w, h, action)
