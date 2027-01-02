import re
from pathlib import Path

import pytest

from trainer_app.cli import demo_connectors, load_workout, wanted_workout
from trainer_app.riding.readings import Source
from trainer_app.workouts.workout import FreeRide, Workout


async def test_demo_connects_to_a_simulated_trainer_strap_and_power_meter() -> None:
    names = {}
    for source, connect in demo_connectors().items():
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


def test_without_a_workout_file_the_ride_is_a_30_minute_free_ride_which_needs_no_ftp() -> None:
    assert load_workout(None, ftp=None) == Workout("Free ride", (FreeRide(1800, label="Free ride"),))


def test_a_missing_workout_file_stops_the_app(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="cannot be read"):
        load_workout(tmp_path / "nothing.txt", ftp=250)
