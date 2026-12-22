from trainer_app.readings import Readings, Sample, Source

TRAINER = Sample(power_w=200, cadence_rpm=90, speed_kmh=32.5, heart_rate_bpm=120)


def test_shows_what_the_trainer_sends() -> None:
    readings = Readings()
    readings.record(Source.TRAINER, TRAINER, at=10.0)
    assert readings.shown(at=10.5) == TRAINER


def test_the_strap_heart_rate_wins_over_the_trainer() -> None:
    readings = Readings()
    readings.record(Source.HEART_RATE_STRAP, Sample(heart_rate_bpm=142), at=10.0)
    readings.record(Source.TRAINER, TRAINER, at=10.2)
    assert readings.shown(at=10.5) == Sample(power_w=200, cadence_rpm=90, speed_kmh=32.5, heart_rate_bpm=142)


def test_falls_back_to_the_trainer_heart_rate_once_the_strap_is_quiet_for_3_s() -> None:
    readings = Readings()
    readings.record(Source.HEART_RATE_STRAP, Sample(heart_rate_bpm=142), at=10.0)
    readings.record(Source.TRAINER, TRAINER, at=12.9)
    assert readings.shown(at=12.9).heart_rate_bpm == 142
    readings.record(Source.TRAINER, TRAINER, at=13.1)
    assert readings.shown(at=13.1).heart_rate_bpm == 120


def test_a_quiet_trainer_shows_nothing() -> None:
    readings = Readings()
    readings.record(Source.TRAINER, TRAINER, at=10.0)
    assert readings.shown(at=13.1) == Sample()


def test_a_trainer_without_a_paired_strap_reports_no_heart_rate() -> None:
    readings = Readings()
    readings.record(Source.TRAINER, Sample(power_w=200, heart_rate_bpm=0), at=10.0)
    assert readings.shown(at=10.0).heart_rate_bpm is None
