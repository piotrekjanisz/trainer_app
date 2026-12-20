import pytest

from suito_trainer.cli import Erg, Free, Input, Invalid, Nudge, Resistance, SetMode, nudged, parse_input


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("erg 200", SetMode(Erg(200))),
        ("r 37.5", SetMode(Resistance(37.5))),
        ("+", Nudge(None, up=True)),
        ("- 20", Nudge(20, up=False)),
        ("erg fast", Invalid("not a number: fast")),
        ("spin", Invalid("unknown command: spin")),
    ],
)
def test_parse_input(line: str, expected: Input) -> None:
    assert parse_input(line) == expected


def test_nudge_moves_the_current_target() -> None:
    assert nudged(Erg(200), Nudge(None, up=True)) == Erg(210)
    assert nudged(Resistance(40), Nudge(10, up=False)) == Resistance(30)
    assert nudged(Free(), Nudge(None, up=True)) is None
