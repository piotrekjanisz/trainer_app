import pytest

from trainer_app.workouts.power_zone import Zone


@pytest.mark.parametrize(
    ("percent", "zone"),
    [
        (0, Zone.Z1),
        (55, Zone.Z1),
        (56, Zone.Z2),
        (75, Zone.Z2),
        (76, Zone.Z3),
        (90, Zone.Z3),
        (91, Zone.Z4),
        (105, Zone.Z4),
        (106, Zone.Z5),
        (120, Zone.Z5),
        (121, Zone.Z6),
        (150, Zone.Z6),
        (151, Zone.Z7),
        (400, Zone.Z7),
    ],
)
def test_each_zone_goes_up_to_and_includes_its_limit(percent: int, zone: Zone) -> None:
    assert Zone.of(watts=percent, ftp=100) is zone


@pytest.mark.parametrize(
    ("watts", "zone"),
    [(138, Zone.Z1), (139, Zone.Z2)],  # 55.2% and 55.6% of 250 W
)
def test_the_zone_is_judged_on_the_whole_percentage_of_ftp(watts: int, zone: Zone) -> None:
    assert Zone.of(watts, ftp=250) is zone
