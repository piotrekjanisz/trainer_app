from trainer_app.modes import Erg, Free, Resistance, nudged


def test_nudge_moves_the_current_target() -> None:
    assert nudged(Erg(200), up=True) == Erg(210)
    assert nudged(Resistance(40), up=False) == Resistance(35)
    assert nudged(Free(), up=True) is None
