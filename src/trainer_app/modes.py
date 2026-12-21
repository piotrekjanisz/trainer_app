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


def nudged(mode: Mode, up: bool, trainer_step_percent: float = 0.0) -> Erg | Resistance | None:
    """Moves resistance by at least the trainer's own step, as a smaller change would round back to the same level."""
    sign = 1 if up else -1
    match mode:
        case Free():
            return None
        case Erg(watts):
            return Erg(watts + sign * ERG_STEP_W)
        case Resistance(percent):
            return Resistance(percent + sign * max(RESISTANCE_STEP_PERCENT, trainer_step_percent))


def describe(mode: Mode) -> str:
    match mode:
        case Free():
            return "free ride"
        case Erg(watts):
            return f"ERG {watts} W"
        case Resistance(percent):
            return f"resistance {percent:.0f}%"
