"""What the ride screen says: its texts, the roles of their colours and its buttons, from the view of the ride.

Pure: the window draws it, and decides where and in which colours. The workout strip is in `strip.py`.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import Enum, auto

from trainer_app.devices import DEVICES
from trainer_app.link import Connected, Looking, Retrying, Status
from trainer_app.modes import Erg, Resistance
from trainer_app.power_match import Correction, Learning, Level
from trainer_app.readings import Source
from trainer_app.ride_control import View
from trainer_app.workout_ride import EXTENSION_S, StepView, WorkoutView

GAUGE_END = 0.40  # this share off the target, either way, is the end of the gauge's arc
MISSING = "––"


class Role(Enum):
    """What a colour is for."""

    INK = auto()
    MUTED = auto()
    GOOD = auto()
    WARNING = auto()
    ERROR = auto()


class Action(Enum):
    """What a press of a button or a key does."""

    PAUSE = auto()
    ERG = auto()
    RESISTANCE = auto()
    POWER_MATCH = auto()
    FULL_SCREEN = auto()
    LESS_POWER = auto()
    MORE_POWER = auto()
    LESS_RESISTANCE = auto()
    MORE_RESISTANCE = auto()
    DEVICES = auto()
    QUIT = auto()
    CONFIRM = auto()  # and close, in a dialog
    CLOSE = auto()


@dataclass(frozen=True)
class Words:
    text: str
    role: Role = Role.INK


@dataclass(frozen=True)
class Metric:
    label: str
    value: Words
    unit: str


@dataclass(frozen=True)
class Gauge:
    """The needle, the colour and the words are all of the 3 s mean, so they never disagree; `power` is the latest."""

    power: str
    target: str | None
    needle: float | None  # -1 to 1, the ends of the arc, with the target at 0; None leaves the track empty
    words: Words
    trainer: Metric | None  # the trainer's own power, while a power meter is sending
    match: Metric | None  # and power match


@dataclass(frozen=True)
class Left:
    """The time: what is left of the step or the Extension, or what was ridden."""

    title: str
    clock: Words
    note: str
    next: str | None


@dataclass(frozen=True)
class DeviceLine:
    role: Role  # of its dot
    label: str
    detail: str  # its name, or what is wrong
    battery: str


@dataclass(frozen=True)
class Button:
    action: Action
    label: str
    key: str
    filled: bool = False


@dataclass(frozen=True)
class Stepper:
    """A pair of - and +, with the value they change between them."""

    less: Action
    more: Action
    less_key: str
    more_key: str
    label: str
    value: str


@dataclass(frozen=True)
class Screen:
    name: str  # the workout's
    devices: tuple[DeviceLine, ...]
    left: Left
    gauge: Gauge
    right: tuple[Metric, ...]
    ridden: str
    how_to_go_on: str  # while the clock is stopped
    buttons: tuple[Button, ...]
    steppers: tuple[Stepper, ...]


def screen(view: View, statuses: Mapping[Source, Status]) -> Screen:
    """`statuses` as in `Ride.statuses`: a trainer missing from it is not chosen."""
    return Screen(
        name="" if view.workout is None else view.workout.name,
        devices=_devices(statuses),
        left=_faded(_left(view)) if view.stopped else _left(view),
        gauge=_gauge(view),
        right=(
            Metric("Cadence", _number(view.shown.cadence_rpm), "rpm"),
            Metric("Heart rate", _number(view.shown.heart_rate_bpm), "bpm"),
            Metric("Speed", _number(view.shown.speed_kmh, decimals=1), "km/h"),
        ),
        ridden=_ridden(view),
        how_to_go_on=_how_to_go_on(view),
        buttons=(
            Button(Action.PAUSE, "Resume" if view.stopped else "Pause", "space", filled=view.stopped),
            Button(Action.ERG, "ERG", "e", filled=isinstance(view.wanted, Erg)),
            Button(Action.RESISTANCE, "Resistance", "r", filled=isinstance(view.wanted, Resistance)),
            Button(Action.POWER_MATCH, "Power match", "m"),
            Button(Action.FULL_SCREEN, "Full screen", "f"),
        ),
        steppers=_steppers(view),
    )


def clock(seconds: float) -> str:
    """`m:ss`, or `h:mm:ss` from an hour; rounded down to the second."""
    minutes, whole_seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{whole_seconds:02}" if hours else f"{minutes}:{whole_seconds:02}"


def _number(value: float | None, decimals: int = 0) -> Words:
    return Words(MISSING if value is None else f"{value:.{decimals}f}")


def _gauge(view: View) -> Gauge:
    return Gauge(
        power=_number(view.shown.power_w).text,
        target=None if view.target_w is None else str(view.target_w),
        needle=_needle(view),
        words=_gauge_words(view),
        trainer=Metric("Trainer", _number(view.trainer_power_w), "W") if view.show_trainer_power else None,
        match=_match(view.match) if view.show_trainer_power else None,
    )


def _needle(view: View) -> float | None:
    if view.target_w is None or view.mean_power_w is None:
        return None
    off_w = view.mean_power_w - view.target_w
    if view.target_w <= 0:  # no share of it to be off by
        return 0 if off_w == 0 else 1
    return max(-1.0, min(1.0, off_w / view.target_w / GAUGE_END))


def _gauge_words(view: View) -> Words:
    if view.target_w is None:
        if isinstance(view.wanted, Resistance):
            return Words(f"Resistance {view.wanted.percent:.0f}%")
        return Words("Free ride")
    if view.mean_power_w is None:
        return Words("No power", Role.MUTED)
    if view.in_target:
        return Words("On target", Role.GOOD)
    off_w = view.mean_power_w - view.target_w
    return Words(f"{abs(off_w):.0f} W {'over' if off_w > 0 else 'under'}", Role.WARNING)


def _match(match: Learning | Correction | None) -> Metric:
    match match:
        case None:
            return Metric("Match", Words("Off"), "")
        case Learning():
            return Metric("Match", Words("Learning…"), "")
        case Correction(percent, level):
            label, role = {
                Level.OK: ("Match", Role.INK),
                Level.WARNING: ("Match, far off", Role.WARNING),
                Level.ERROR: ("Match, too far off", Role.ERROR),
            }[level]
            return Metric(label, Words(f"{percent:+.1f}%", role), "")


def _left(view: View) -> Left:
    workout = view.workout
    if workout is None:
        return Left("Time ridden", Words(clock(view.elapsed_s)), "", None)
    left = clock(workout.interval_left_s)
    if workout.step_index is None:
        return Left("Workout done", Words(left), "left in this extension", None)
    return Left(
        title=_step_title(workout, workout.step_index),
        clock=Words(left, Role.WARNING if workout.ending_soon else Role.INK),
        note="left in this step",
        next=_next_step(workout, workout.step_index),
    )


def _faded(left: Left) -> Left:
    """While the clock is stopped."""
    return replace(left, clock=replace(left.clock, role=Role.MUTED))


def _step_title(workout: WorkoutView, index: int) -> str:
    step = workout.steps[index]
    repeat = "" if step.repeat is None else "{}/{}".format(*step.repeat)
    return " ".join(part for part in (step.label, repeat) if part) or f"Step {index + 1} of {len(workout.steps)}"


def _next_step(workout: WorkoutView, index: int) -> str:
    """After the last step comes an Extension, which is ridden like a free-ride step."""
    if index + 1 == len(workout.steps):
        return f"{clock(EXTENSION_S)} free ride"
    step = workout.steps[index + 1]
    return f"{clock(step.duration_s)} {_target(step)}"


def _target(step: StepView) -> str:
    if step.from_w is None:
        return "free ride"
    return f"ramp {step.from_w}–{step.to_w} W" if step.ramp else f"at {step.from_w} W"


def _devices(statuses: Mapping[Source, Status]) -> tuple[DeviceLine, ...]:
    return tuple(
        _device(DEVICES[source].label, statuses.get(source))
        for source in DEVICES
        if source in statuses or source is Source.TRAINER
    )


def _device(label: str, status: Status | None) -> DeviceLine:
    match status:
        case None:
            return DeviceLine(Role.MUTED, label, "Not chosen", "")
        case Looking():
            return DeviceLine(Role.WARNING, label, "Looking…", "")
        case Connected(name, _, details):
            battery = details.removeprefix("battery ") if details.startswith("battery ") else ""
            return DeviceLine(Role.GOOD, label, name, battery)
        case Retrying(reason):
            return DeviceLine(Role.ERROR, f"{label}, retrying", reason, "")


def _ridden(view: View) -> str:
    ridden = clock(view.elapsed_s)
    if view.workout is None:
        return f"{ridden} ridden"
    planned = clock(view.workout.duration_s)
    return f"{ridden} ridden, workout {planned}" if view.workout.over else f"{ridden} of {planned}"


def _how_to_go_on(view: View) -> str:
    if not view.stopped:
        return ""
    if not view.pedalling_starts_it:
        return "Paused, press space"
    return "Pedal to start" if view.elapsed_s == 0 else "Paused, pedal to resume"


def _steppers(view: View) -> tuple[Stepper, ...]:
    steppers = []
    if view.power_adjustable:
        if view.workout is not None and not view.workout.over:
            label, value = "Intensity", f"{view.workout.intensity_percent}%"
        else:
            label, value = "ERG target", f"{view.target_w} W"
        steppers.append(Stepper(Action.LESS_POWER, Action.MORE_POWER, "←", "→", label, value))
    if view.resistance_adjustable and isinstance(view.wanted, Resistance):
        value = f"{view.wanted.percent:.0f}%"
        steppers.append(Stepper(Action.LESS_RESISTANCE, Action.MORE_RESISTANCE, "↓", "↑", "Resistance", value))
    return tuple(steppers)
