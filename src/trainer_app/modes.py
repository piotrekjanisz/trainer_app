"""What the rider can ask of the trainer."""

from dataclasses import dataclass

ERG_STEP_W = 10
RESISTANCE_STEP_PERCENT = 5.0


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


def nudged(mode: Mode, up: bool) -> Erg | Resistance | None:
    sign = 1 if up else -1
    match mode:
        case Free():
            return None
        case Erg(watts):
            return Erg(watts + sign * ERG_STEP_W)
        case Resistance(percent):
            return Resistance(percent + sign * RESISTANCE_STEP_PERCENT)


def describe(mode: Mode) -> str:
    match mode:
        case Free():
            return "free ride"
        case Erg(watts):
            return f"ERG {watts} W"
        case Resistance(percent):
            return f"resistance {percent:.0f}%"
