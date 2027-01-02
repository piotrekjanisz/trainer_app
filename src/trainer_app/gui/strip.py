"""The strip along the bottom of the ride screen: how wide and high it is, and the line of the power ridden. Pure."""

from collections.abc import Sequence

from trainer_app.riding.scaled_workout import WorkoutView

FREE_SPAN_S = 600  # to start with, without a workout
GROWTH_S = 300  # each time the clock reaches the strip's end
LEAST_TOP_W = 100.0


def span_s(elapsed_s: float, workout: WorkoutView | None) -> int:
    """The time the whole strip stands for, which is always the whole ride."""
    first_s = FREE_SPAN_S if workout is None else workout.duration_s
    return first_s if elapsed_s < first_s else first_s + (int(elapsed_s - first_s) // GROWTH_S + 1) * GROWTH_S


def top_w(history: Sequence[float | None], workout: WorkoutView | None) -> float:
    """The highest power on it, ridden or planned."""
    ridden = max((watts for watts in history if watts is not None), default=0.0)
    steps = () if workout is None else workout.steps
    planned = max((max(step.from_w or 0, step.to_w or 0) for step in steps), default=0)
    return max(LEAST_TOP_W, ridden, planned)


def power_lines(history: Sequence[float | None], span_s: int, width_px: int) -> list[list[tuple[float, float]]]:
    """The power ridden as lines of (x in pixels, watts), one for each stretch without a gap.

    At most a point a pixel, each the mean of the seconds that fall on it.
    """
    fine = span_s <= width_px  # a second is at least a pixel wide
    points = len(history) if fine else (len(history) - 1) * width_px // span_s + 1
    lines: list[list[tuple[float, float]]] = [[]]
    for point in range(points):
        if fine:
            x, watts = point * width_px / span_s, history[point]
        else:
            first, end = -(-point * span_s // width_px), -(-(point + 1) * span_s // width_px)
            seconds = [watts for watts in history[first:end] if watts is not None]
            x, watts = point, sum(seconds) / len(seconds) if seconds else None
        if watts is not None:
            lines[-1].append((x, watts))
        elif lines[-1]:
            lines.append([])
    return [line for line in lines if line]
