"""The power as the rider is judged by it: the mean over the last 3 s, now and for each second ridden.

Samples and time in; no Bluetooth or screen here.
"""

from collections import deque

from trainer_app.riding.readings import Source

MEAN_WINDOW_S = 3.0


class PowerHistory:
    def __init__(self) -> None:
        self._recent: dict[Source, deque[tuple[float, float]]] = {}  # (at, watts) from each source, over the window
        self.points: tuple[float | None, ...] = ()  # the mean at each second of the clock; None where no power came in

    def record(self, source: Source, watts: float, at: float) -> None:
        recent = self._recent.setdefault(source, deque())
        recent.append((at, watts))
        while recent[0][0] <= at - MEAN_WINDOW_S:
            recent.popleft()

    def mean_w(self, source: Source, at: float) -> float | None:
        """Of one source's power alone, so that a change of source mixes no two; None when it sent nothing lately."""
        recent = [watts for sent, watts in self._recent.get(source, ()) if sent > at - MEAN_WINDOW_S]
        return sum(recent) / len(recent) if recent else None

    def reach(self, elapsed_s: float, mean_w: float | None) -> None:
        """The clock has run on to `elapsed_s`; a second it passed since the last call gets the mean of now too."""
        missing = int(elapsed_s) + 1 - len(self.points)
        if missing > 0:
            self.points += (mean_w,) * missing
