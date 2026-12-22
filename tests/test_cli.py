import pytest

from trainer_app.cli import Bluetooth, Simulated, connectors, wanted_devices
from trainer_app.readings import Source


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        ([], {Source.TRAINER: Bluetooth()}),
        (["--name", "SUITO"], {Source.TRAINER: Bluetooth(name="SUITO")}),
        (["--hr"], {Source.TRAINER: Bluetooth(), Source.HEART_RATE_STRAP: Bluetooth()}),
        (["--hr", "Polar"], {Source.TRAINER: Bluetooth(), Source.HEART_RATE_STRAP: Bluetooth(name="Polar")}),
        (["--hr-address", "AA:BB"], {Source.TRAINER: Bluetooth(), Source.HEART_RATE_STRAP: Bluetooth(address="AA:BB")}),
        (["--demo"], {Source.TRAINER: Simulated()}),
        (["--demo", "--hr"], {Source.TRAINER: Simulated(), Source.HEART_RATE_STRAP: Simulated()}),
    ],
)
def test_flags_choose_the_devices(argv: list[str], expected: dict[Source, Bluetooth | Simulated]) -> None:
    assert wanted_devices(argv) == expected


async def test_demo_connects_to_a_simulated_trainer_and_strap() -> None:
    names = {}
    for source, connect in connectors(wanted_devices(["--demo", "--hr"])).items():
        async with connect(lambda: None) as device:
            names[source] = device.name
    assert names == {Source.TRAINER: "Simulated trainer", Source.HEART_RATE_STRAP: "Simulated strap"}
