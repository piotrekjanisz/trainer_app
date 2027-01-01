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
    cadence_age_s: float = 0.0  # how long before it the crank last turned: a power meter keeps sending its last cadence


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

        def __first[T](field: Callable[[Sample], T | None], *sources: Source) -> T | None:
            for source in sources:
                value = field(fresh.get(source, Sample()))
                if value is not None:
                    return value
            return None

        cadence = __first(
            lambda sample: None if sample.cadence_rpm is None else sample, Source.POWER_METER, Source.TRAINER
        )
        return Sample(
            power_w=__first(lambda sample: sample.power_w, Source.POWER_METER, Source.TRAINER),
            cadence_rpm=None if cadence is None else cadence.cadence_rpm,
            speed_kmh=__first(lambda sample: sample.speed_kmh, Source.TRAINER),
            heart_rate_bpm=__first(lambda sample: sample.heart_rate_bpm, Source.HEART_RATE_STRAP, Source.TRAINER),
            cadence_age_s=0.0 if cadence is None else cadence.cadence_age_s,
        )

    def latest(self, source: Source, at: float) -> Sample:
        """What one source sent last, or an empty sample once it is stale."""
        return self._fresh(at).get(source, Sample())

    def _fresh(self, at: float) -> dict[Source, Sample]:
        return {source: sample for source, (sample, sent) in self._latest.items() if at - sent <= STALE_AFTER_S}
