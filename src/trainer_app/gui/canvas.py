"""Drawing on a pygame surface: text, boxes and dots, in units that scale with the window.

A window is always at least 1600 x 900 units, however many pixels that is.
"""

from collections import OrderedDict
from collections.abc import Callable, Hashable
from pathlib import Path
from typing import Literal

import pygame

FONTS = Path(__file__).parent / "fonts"
UNITS_WIDE, UNITS_HIGH = 1600, 900
KEPT_IMAGES = 500  # more than one screen has, so that a steady screen draws nothing twice
OVERSIZE = 4  # small shapes are drawn this much larger and scaled down, for smooth edges

type Align = Literal["left", "centre", "right"]
type Weight = Literal["Barlow-Medium", "Barlow-SemiBold", "BarlowSemiCondensed-SemiBold"]
MEDIUM: Weight = "Barlow-Medium"
BOLD: Weight = "Barlow-SemiBold"
NUMBERS: Weight = "BarlowSemiCondensed-SemiBold"


def mix(a: pygame.Color, b: pygame.Color, share_of_b: float) -> pygame.Color:
    return a.lerp(b, share_of_b)


class Canvas:
    def __init__(self) -> None:
        self._fonts: dict[tuple[Weight, int], pygame.font.Font] = {}
        self._images: OrderedDict[Hashable, pygame.Surface] = OrderedDict()
        self.start(pygame.Surface((UNITS_WIDE, UNITS_HIGH)))

    def start(self, surface: pygame.Surface) -> None:
        """What to draw on from now on."""
        self.surface = surface
        width_px, height_px = surface.get_size()
        self.unit_px = max(0.01, min(width_px / UNITS_WIDE, height_px / UNITS_HIGH))
        self.w, self.h = width_px / self.unit_px, height_px / self.unit_px

    def px(self, units: float) -> int:
        return round(units * self.unit_px)

    def rect(self, x: float, y: float, w: float, h: float) -> pygame.Rect:
        """In pixels, without gaps between neighbours."""
        left, top = self.px(x), self.px(y)
        return pygame.Rect(left, top, max(1, self.px(x + w) - left), max(1, self.px(y + h) - top))

    def kept(self, key: Hashable, draw: Callable[[], pygame.Surface]) -> pygame.Surface:
        """The image drawn for `key` before, or drawn now; the ones not used for longest go first."""
        image = self._images.get(key)
        if image is None:
            image = self._images[key] = draw()
            if len(self._images) > KEPT_IMAGES:
                self._images.popitem(last=False)
        else:
            self._images.move_to_end(key)
        return image

    # Text. `y` is the baseline.

    def width(self, text: str, size: float, weight: Weight = MEDIUM) -> float:
        return self._font(size, weight).size(text)[0] / self.unit_px

    def wrapped(self, text: str, size: float, max_width: float, max_lines: int, weight: Weight = MEDIUM) -> list[str]:
        """Broken between words into lines; what is beyond the last one stays on it, for `text` to cut short."""
        lines: list[str] = []
        for word in text.split():
            longer = f"{lines[-1]} {word}" if lines else word
            if lines and (len(lines) == max_lines or self.width(longer, size, weight) <= max_width):
                lines[-1] = longer
            else:
                lines.append(word)
        return lines

    def text(
        self,
        text: str,
        x: float,
        y: float,
        size: float,
        color: pygame.Color,
        weight: Weight = MEDIUM,
        align: Align = "left",
        max_width: float | None = None,
    ) -> float:
        """Returns its width; cut short with an ellipsis when wider than `max_width`."""
        if max_width is not None:
            text = self._cut(text, size, weight, max_width)
        if not text:
            return 0
        font = self._font(size, weight)
        key = ("text", text, weight, self._font_px(size), tuple(color))
        image = self.kept(key, lambda: font.render(text, True, color))
        width_px = image.get_width()
        left_px = self.px(x) - {"left": 0, "centre": width_px // 2, "right": width_px}[align]
        self.surface.blit(image, (left_px, self.px(y) - font.get_ascent()))
        return width_px / self.unit_px

    def number(self, text: str, x: float, y: float, size: float, color: pygame.Color, align: Align = "left") -> float:
        """Its digits are all as wide as each other, so that a changing number stays put. Returns its width."""
        cells = self._cells(text, size)
        width = sum(cells)
        left = x - {"left": 0, "centre": width / 2, "right": width}[align]
        for character, cell in zip(text, cells, strict=True):
            self.text(character, left + cell / 2, y, size, color, NUMBERS, "centre")
            left += cell
        return width

    def number_width(self, text: str, size: float) -> float:
        return sum(self._cells(text, size))

    def _cells(self, text: str, size: float) -> list[float]:
        digit = self.width("0", size, NUMBERS)
        narrow = {":": 0.8}  # the font leaves a colon more room than a clock wants
        return [
            digit if character.isdigit() else self.width(character, size, NUMBERS) * narrow.get(character, 1)
            for character in text
        ]

    def _cut(self, text: str, size: float, weight: Weight, max_width: float) -> str:
        if self.width(text, size, weight) <= max_width:
            return text
        while text and self.width(f"{text}…", size, weight) > max_width:
            text = text[:-1].rstrip()
        return f"{text}…"

    def _font_px(self, size: float) -> int:
        return max(4, self.px(size))

    def _font(self, size: float, weight: Weight) -> pygame.font.Font:
        key = (weight, self._font_px(size))
        if key not in self._fonts:
            self._fonts[key] = pygame.font.Font(FONTS / f"{weight}.ttf", key[1])
        return self._fonts[key]

    # Shapes.

    def box(self, x: float, y: float, w: float, h: float, color: pygame.Color, radius: float = 0) -> None:
        rect = self.rect(x, y, w, h)
        r = min(self.px(radius), rect.w // 2, rect.h // 2)
        if r < 1:
            self.surface.fill(color, rect)
            return
        disc = self._disc(r, color)  # its quarters are the corners
        for right in (0, 1):
            for bottom in (0, 1):
                corner = (rect.right - r if right else rect.x, rect.bottom - r if bottom else rect.y)
                self.surface.blit(disc, corner, (right * r, bottom * r, r, r))
        self.surface.fill(color, (rect.x + r, rect.y, rect.w - 2 * r, rect.h))
        self.surface.fill(color, (rect.x, rect.y + r, r, rect.h - 2 * r))
        self.surface.fill(color, (rect.right - r, rect.y + r, r, rect.h - 2 * r))

    def dot(self, x: float, y: float, radius: float, color: pygame.Color) -> None:
        r = max(1, self.px(radius))
        self.surface.blit(self._disc(r, color), (self.px(x) - r, self.px(y) - r))

    def ring(self, x: float, y: float, radius: float, color: pygame.Color, inside: pygame.Color) -> None:
        self.dot(x, y, radius, color)
        self.dot(x, y, radius * 0.6, inside)

    def arrow(self, x: float, y: float, size: float, color: pygame.Color, points: str) -> None:
        """Centred on `x` and `y`, and drawn, as the font has none; `points` is one of ← → ↑ ↓."""

        def __draw() -> pygame.Surface:
            side = self.px(size)
            big = pygame.Surface((side * OVERSIZE, side * OVERSIZE), pygame.SRCALPHA)
            big.fill((color.r, color.g, color.b, 0))
            k, stroke = side * OVERSIZE, max(1, round(side * OVERSIZE * 0.12))
            pygame.draw.line(big, color, (0.1 * k, 0.5 * k), (0.85 * k, 0.5 * k), stroke)
            pygame.draw.polygon(big, color, [(0.9 * k, 0.5 * k), (0.55 * k, 0.2 * k), (0.55 * k, 0.8 * k)])
            image = pygame.transform.smoothscale(big, (side, side))
            return pygame.transform.rotate(image, {"→": 0, "↑": 90, "←": 180, "↓": 270}[points])

        image = self.kept(("arrow", points, self.px(size), tuple(color)), __draw)
        self.surface.blit(image, (self.px(x) - image.get_width() // 2, self.px(y) - image.get_height() // 2))

    def _disc(self, r: int, color: pygame.Color) -> pygame.Surface:
        def __draw() -> pygame.Surface:
            big = pygame.Surface((2 * r * OVERSIZE, 2 * r * OVERSIZE), pygame.SRCALPHA)
            big.fill((color.r, color.g, color.b, 0))
            pygame.draw.circle(big, color, (r * OVERSIZE, r * OVERSIZE), r * OVERSIZE)
            return pygame.transform.smoothscale(big, (2 * r, 2 * r))

        return self.kept(("disc", r, tuple(color)), __draw)
