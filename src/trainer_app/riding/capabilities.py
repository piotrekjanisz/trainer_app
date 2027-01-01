"""What a trainer can do, and its answer when it does not take a target."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ResistanceRange:
    """Resistance levels in tenths, as the trainer reports them."""

    minimum: int
    maximum: int
    step: int

    def tenths_at(self, percent: float) -> int:
        clamped = min(max(percent, 0.0), 100.0)
        raw = self.minimum + clamped / 100 * (self.maximum - self.minimum)
        return self.minimum + round((raw - self.minimum) / self.step) * self.step

    @property
    def step_percent(self) -> float:
        return self.percent_of(self.minimum + self.step)

    def percent_of(self, tenths: float) -> float:
        if self.maximum == self.minimum:
            return 0.0
        return (tenths - self.minimum) / (self.maximum - self.minimum) * 100


@dataclass(frozen=True)
class PowerRange:
    minimum: int
    maximum: int

    def clamp(self, watts: int) -> int:
        return min(max(watts, self.minimum), self.maximum)


@dataclass(frozen=True)
class Capabilities:
    """A range is None when the trainer does not accept that kind of target."""

    resistance: ResistanceRange | None
    power: PowerRange | None


@dataclass(frozen=True)
class Rejected:
    """The trainer did not take a target; the reason is for the rider."""

    reason: str
