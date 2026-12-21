from trainer_app.ftms import ResistanceRange
from trainer_app.modes import Erg, Free, Resistance, nudged


def test_nudge_moves_the_current_target() -> None:
    assert nudged(Erg(200), up=True) == Erg(205)
    assert nudged(Resistance(40), up=False) == Resistance(39)
    assert nudged(Free(), up=True) is None


def test_nudge_always_reaches_the_next_level_of_a_coarse_trainer() -> None:
    levels = ResistanceRange(minimum=0, maximum=200, step=10)
    target = nudged(Resistance(50), up=True, trainer_step_percent=levels.step_percent)
    assert target == Resistance(55)
    assert levels.tenths_at(55) == 110
