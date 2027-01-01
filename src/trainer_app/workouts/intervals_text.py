"""A parser from a subset of intervals.icu's workout text into the workout model (ADR 0003).

Accepted: section headers (`Warmup`), repeat headers (`Main set 4x`, `4x`) whose block runs until the next blank line,
and steps `- [label] <duration> <target>` with durations such as `30s`, `5m`, `1h`, `1m30s` and targets `75%`,
`250w`, `ramp 50-75%`, `ramp 150-250w` or `freeride`. Anything else is refused, naming the line.
"""

import re
from pathlib import Path

from trainer_app.workouts.workout import FreeRide, PercentFtp, Ramp, Repeat, Steady, Step, Target, Watts, Workout

_DURATION = r"(?=\d)(?:(?P<h>\d+)h)?(?:(?P<m>\d+)m)?(?:(?P<s>\d+)s)?"
_TARGET = r"(?P<value>\d+)(?P<unit>[%w])|ramp\s+(?P<start>\d+)-(?P<end>\d+)(?P<ramp_unit>[%w])|(?P<free>freeride)"
_STEP = re.compile(rf"-\s+(?:(?P<label>.+?)\s+)??{_DURATION}\s+(?:{_TARGET})")
_REPEAT = re.compile(r"(?:(?P<label>.*?)\s+)?(?P<count>\d+)x")

# What a step line that is not accepted uses, checked in this order.
_UNSUPPORTED = (
    (re.compile(r"\s\d+(?:\.\d+)?(?:km|mi|mtr)\b"), "distance durations"),
    (re.compile(r"\d\s*rpm\b", re.IGNORECASE), "cadence targets"),
    (re.compile(r"\b(?:HR|LTHR|bpm)\b|\dbpm\b", re.IGNORECASE), "heart-rate targets"),
    (re.compile(r"\bpace\b|/km|/mi\b", re.IGNORECASE), "pace targets"),
    (re.compile(r"\bZ\d\b", re.IGNORECASE), "zones"),
    (re.compile(r"\d+-\d+\s*[%w]", re.IGNORECASE), "ranges"),
)


class UnsupportedWorkout(ValueError):
    """The workout text uses something this parser refuses, on the given line (counted from 1)."""

    def __init__(self, line: int, reason: str) -> None:
        super().__init__(f"line {line}: {reason}")
        self.line = line


def _target(value: str, unit: str) -> Target:
    return Watts(int(value)) if unit == "w" else PercentFtp(int(value))


def _step(step: re.Match[str], label: str | None) -> Step:
    duration_s = int(step["h"] or 0) * 3600 + int(step["m"] or 0) * 60 + int(step["s"] or 0)
    if step["free"]:
        return FreeRide(duration_s, label)
    if step["start"]:
        unit = step["ramp_unit"]
        return Ramp(duration_s, _target(step["start"], unit), _target(step["end"], unit), label)
    return Steady(duration_s, _target(step["value"], step["unit"]), label)


def _refusal(line: str) -> str:
    for pattern, what in _UNSUPPORTED:
        if pattern.search(line):
            return f"{what} are not supported: {line}"
    return f"this line cannot be read: {line}"


def parse(text: str, name: str) -> Workout:
    items: list[Step | Repeat] = []
    section: str | None = None
    repeat: tuple[int, list[Step]] | None = None

    def end_repeat() -> None:
        nonlocal repeat
        if repeat:
            items.append(Repeat(repeat[0], tuple(repeat[1])))
            repeat = None

    for number, line in enumerate((line.strip() for line in text.splitlines()), 1):
        if not line:
            end_repeat()
            section = None
        elif line.startswith("-"):
            step = _STEP.fullmatch(line)
            if not step:
                raise UnsupportedWorkout(number, _refusal(line))
            (repeat[1] if repeat else items).append(_step(step, step["label"] or section))
        elif header := _REPEAT.fullmatch(line):
            if repeat:
                raise UnsupportedWorkout(number, f"nested repeats are not supported: {line}")
            section = header["label"]
            repeat = (int(header["count"]), [])
        elif repeat:
            raise UnsupportedWorkout(number, f"a repeat block ends with a blank line, before a new section: {line}")
        else:
            section = line
    end_repeat()
    return Workout(name, tuple(items))


def read(path: Path) -> Workout:
    """The workout in a .txt file, named after the file without its extension."""
    return parse(path.read_text(), path.stem)
