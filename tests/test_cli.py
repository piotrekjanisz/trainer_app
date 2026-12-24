import re
from pathlib import Path

import pytest

from trainer_app.cli import Bluetooth, Simulated, connectors, load_workout, wanted_devices, wanted_workout
from trainer_app.readings import Source


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        ([], {Source.TRAINER: Bluetooth()}),
        (["--name", "SUITO"], {Source.TRAINER: Bluetooth(name="SUITO")}),
        (["--hr"], {Source.TRAINER: Bluetooth(), Source.HEART_RATE_STRAP: Bluetooth()}),
        (["--hr", "Polar"], {Source.TRAINER: Bluetooth(), Source.HEART_RATE_STRAP: Bluetooth(name="Polar")}),
        (["--hr-address", "AA:BB"], {Source.TRAINER: Bluetooth(), Source.HEART_RATE_STRAP: Bluetooth(address="AA:BB")}),
        (["--power"], {Source.TRAINER: Bluetooth(), Source.POWER_METER: Bluetooth()}),
        (["--power", "Assioma"], {Source.TRAINER: Bluetooth(), Source.POWER_METER: Bluetooth(name="Assioma")}),
        (["--power-address", "CC:DD"], {Source.TRAINER: Bluetooth(), Source.POWER_METER: Bluetooth(address="CC:DD")}),
        (["--demo"], {Source.TRAINER: Simulated()}),
        (["--demo", "--hr"], {Source.TRAINER: Simulated(), Source.HEART_RATE_STRAP: Simulated()}),
    ],
)
def test_flags_choose_the_devices(argv: list[str], expected: dict[Source, Bluetooth | Simulated]) -> None:
    assert wanted_devices(argv) == expected


async def test_demo_connects_to_a_simulated_trainer_strap_and_power_meter() -> None:
    names = {}
    for source, connect in connectors(wanted_devices(["--demo", "--hr", "--power"])).items():
        async with connect(lambda: None) as device:
            names[source] = device.name
    assert names == {
        Source.TRAINER: "Simulated trainer",
        Source.HEART_RATE_STRAP: "Simulated strap",
        Source.POWER_METER: "Simulated power meter",
    }


def test_workout_flag_names_the_file_to_ride() -> None:
    assert wanted_workout(["--demo", "--workout", "threshold.txt"]) == Path("threshold.txt")
    assert wanted_workout(["--demo"]) is None


def test_a_workout_is_loaded_in_watts_with_the_ftp(tmp_path: Path) -> None:
    path = tmp_path / "threshold.txt"
    path.write_text("- 5m 50%\n")
    workout = load_workout(path, ftp=250)
    moment = workout.at(0)
    assert moment is not None
    assert (workout.name, moment.target_w) == ("threshold", 125)


@pytest.mark.parametrize(
    ("text", "ftp", "message"),
    [
        ("- 5m 50%\n", None, "the workout's targets are in % FTP, but the FTP is missing"),
        ("- 5m 50%\n- 1km 200w\n", 250, "line 2: distance durations are not supported: - 1km 200w"),
    ],
)
def test_a_workout_that_cannot_be_ridden_stops_the_app_saying_why(
    tmp_path: Path, text: str, ftp: int | None, message: str
) -> None:
    path = tmp_path / "w.txt"
    path.write_text(text)
    with pytest.raises(SystemExit, match=f"^{re.escape(f'{path}: {message}')}$"):
        load_workout(path, ftp)


def test_a_missing_workout_file_stops_the_app(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="cannot be read"):
        load_workout(tmp_path / "nothing.txt", ftp=250)
