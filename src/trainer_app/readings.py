"""Which source each metric shows: the preferred one while it is sending, otherwise its fallback."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum, auto

STALE_AFTER_S = 3.0


class Source(Enum):
    TRAINER = auto()
    HEART_RATE_STRAP = auto()


@dataclass(frozen=True)
class Sample:
    """Readings from one source; a field it does not measure is None."""

    power_w: float | None = None
    cadence_rpm: float | None = None
    speed_kmh: float | None = None
    heart_rate_bpm: float | None = None


class Readings:
    def __init__(self) -> None:
        self._latest: dict[Source, tuple[Sample, float]] = {}

    def record(self, source: Source, sample: Sample, at: float) -> None:
        """`at` is a time in seconds, on the same clock as `shown`'s."""
        if sample.heart_rate_bpm == 0:  # what trainers send without a paired strap
            sample = replace(sample, heart_rate_bpm=None)
        self._latest[source] = (sample, at)

    def shown(self, at: float) -> Sample:
        """Each field from the first of its sources, preferred first, that sent it recently."""
        fresh = {source: sample for source, (sample, sent) in self._latest.items() if at - sent <= STALE_AFTER_S}

        def __first(field: Callable[[Sample], float | None], *sources: Source) -> float | None:
            for source in sources:
                value = field(fresh.get(source, Sample()))
                if value is not None:
                    return value
            return None

        return Sample(
            power_w=__first(lambda sample: sample.power_w, Source.TRAINER),
            cadence_rpm=__first(lambda sample: sample.cadence_rpm, Source.TRAINER),
            speed_kmh=__first(lambda sample: sample.speed_kmh, Source.TRAINER),
            heart_rate_bpm=__first(lambda sample: sample.heart_rate_bpm, Source.HEART_RATE_STRAP, Source.TRAINER),
        )
