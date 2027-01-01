from trainer_app.riding.capabilities import ResistanceRange
from trainer_app.riding.modes import Erg, Resistance, nudged_erg, nudged_resistance


def test_nudge_moves_the_current_target() -> None:
    assert nudged_erg(Erg(200), up=True) == Erg(205)
    assert nudged_resistance(Resistance(40), up=False) == Resistance(39)


def test_nudge_always_reaches_the_next_level_of_a_coarse_trainer() -> None:
    levels = ResistanceRange(minimum=0, maximum=200, step=10)
    target = nudged_resistance(Resistance(50), up=True, trainer_step_percent=levels.step_percent)
    assert target == Resistance(55)
    assert levels.tenths_at(55) == 110
