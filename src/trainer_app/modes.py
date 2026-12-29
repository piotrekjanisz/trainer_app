"""What the rider can ask of the trainer."""

from dataclasses import dataclass

ERG_STEP_W = 5
RESISTANCE_STEP_PERCENT = 1.0


@dataclass(frozen=True)
class Free:
    pass


@dataclass(frozen=True)
class Erg:
    watts: int


@dataclass(frozen=True)
class Resistance:
    percent: float


Mode = Free | Erg | Resistance


def nudged_erg(mode: Erg, up: bool) -> Erg:
    return Erg(mode.watts + (ERG_STEP_W if up else -ERG_STEP_W))


def nudged_resistance(mode: Resistance, up: bool, trainer_step_percent: float = 0.0) -> Resistance:
    """Moves by at least the trainer's own step, as a smaller change would round back to the same level."""
    step = max(RESISTANCE_STEP_PERCENT, trainer_step_percent)
    return Resistance(mode.percent + (step if up else -step))


def describe(mode: Mode) -> str:
    match mode:
        case Free():
            return "free ride"
        case Erg(watts):
            return f"ERG {watts} W"
        case Resistance(percent):
            return f"resistance {percent:.0f}%"
