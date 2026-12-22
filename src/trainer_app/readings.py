"""Which source each metric shows: the preferred one while it is sending, otherwise its fallback."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum, auto

STALE_AFTER_S = 3.0


class Source(Enum):
    TRAINER = auto()
    HEART_RATE_STRAP = auto()
    POWER_METER = auto()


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
        fresh = self._fresh(at)

        def __first(field: Callable[[Sample], float | None], *sources: Source) -> float | None:
            for source in sources:
                value = field(fresh.get(source, Sample()))
                if value is not None:
                    return value
            return None

        return Sample(
            power_w=__first(lambda sample: sample.power_w, Source.POWER_METER, Source.TRAINER),
            cadence_rpm=__first(lambda sample: sample.cadence_rpm, Source.POWER_METER, Source.TRAINER),
            speed_kmh=__first(lambda sample: sample.speed_kmh, Source.TRAINER),
            heart_rate_bpm=__first(lambda sample: sample.heart_rate_bpm, Source.HEART_RATE_STRAP, Source.TRAINER),
        )

    def latest(self, source: Source, at: float) -> Sample:
        """What one source sent last, or an empty sample once it is stale."""
        return self._fresh(at).get(source, Sample())

    def _fresh(self, at: float) -> dict[Source, Sample]:
        return {source: sample for source, (sample, sent) in self._latest.items() if at - sent <= STALE_AFTER_S}
