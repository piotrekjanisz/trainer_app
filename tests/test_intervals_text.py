from pathlib import Path

import pytest

from trainer_app.workouts.intervals_text import UnsupportedWorkout, parse, read
from trainer_app.workouts.workout import FreeRide, PercentFtp, Ramp, Repeat, Steady, Watts, Workout


def test_reads_a_steady_step_in_watts() -> None:
    assert parse("- 5m 250w", "Tempo") == Workout("Tempo", (Steady(300, Watts(250)),))


@pytest.mark.parametrize(
    ("duration", "seconds"), [("30s", 30), ("5m", 300), ("1h", 3600), ("1m30s", 90), ("1h2m3s", 3723)]
)
def test_reads_every_duration_form(duration: str, seconds: int) -> None:
    assert parse(f"- {duration} 250w", "W").items == (Steady(seconds, Watts(250)),)


def test_reads_a_steady_step_in_percent_of_ftp() -> None:
    assert parse("- 4m 105%", "W").items == (Steady(240, PercentFtp(105)),)


def test_reads_a_ramp_in_percent_of_ftp() -> None:
    assert parse("- 10m ramp 50-75%", "W").items == (Ramp(600, PercentFtp(50), PercentFtp(75)),)


def test_reads_a_ramp_in_watts() -> None:
    assert parse("- 10m ramp 150-250w", "W").items == (Ramp(600, Watts(150), Watts(250)),)


def test_reads_a_free_ride_step() -> None:
    assert parse("- 5m freeride", "W").items == (FreeRide(300),)


def test_a_step_is_labelled_with_its_own_label_or_else_its_section_header() -> None:
    text = """Warmup
- 10m ramp 50-75%
- Spin up 30s 300w

Cooldown
- 5m 50%
"""
    assert parse(text, "W").items == (
        Ramp(600, PercentFtp(50), PercentFtp(75), label="Warmup"),
        Steady(30, Watts(300), label="Spin up"),
        Steady(300, PercentFtp(50), label="Cooldown"),
    )


EXAMPLE = """Warmup
- 10m ramp 50-75%

Main set 4x
- 4m 105%
- 3m 55%

Cooldown
- 5m 50%
"""


def test_a_header_ending_in_nx_repeats_its_block_until_the_next_blank_line() -> None:
    assert parse(EXAMPLE, "Threshold") == Workout(
        "Threshold",
        (
            Ramp(600, PercentFtp(50), PercentFtp(75), label="Warmup"),
            Repeat(
                4,
                (Steady(240, PercentFtp(105), label="Main set"), Steady(180, PercentFtp(55), label="Main set")),
            ),
            Steady(300, PercentFtp(50), label="Cooldown"),
        ),
    )


def test_nx_alone_starts_an_unlabelled_repeat() -> None:
    assert parse("3x\n- 30s 300w\n- 30s 100w\n\n- 5m 100w", "W").items == (
        Repeat(3, (Steady(30, Watts(300)), Steady(30, Watts(100)))),
        Steady(300, Watts(100)),
    )


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("- 5m Z2", "zones"),
        ("- 5m 70-80%", "ranges"),
        ("- 5m 200-250w", "ranges"),
        ("- 5m 75% 90rpm", "cadence"),
        ("- 5m 70% HR", "heart-rate"),
        ("- 5m 140bpm", "heart-rate"),
        ("- 5m 5:00/km Pace", "pace"),
        ("- 2km 75%", "distance"),
        ("- 400mtr 75%", "distance"),
        ("- 5m", "cannot be read"),
        ("- 5m fast", "cannot be read"),
        ("- 75%", "cannot be read"),
    ],
)
def test_refuses_what_is_not_supported_naming_the_line(line: str, reason: str) -> None:
    with pytest.raises(UnsupportedWorkout, match=f"line 3: .*{reason}") as refused:
        parse(f"Warmup\n- 10m 50%\n{line}\n- 5m 50%", "W")
    assert refused.value.line == 3


def test_refuses_a_repeat_inside_a_repeat() -> None:
    with pytest.raises(UnsupportedWorkout, match="line 3: .*nested repeats"):
        parse("Main set 2x\n- 1m 300w\n3x\n- 30s 400w", "W")


def test_refuses_a_section_header_inside_a_repeat_block() -> None:
    with pytest.raises(UnsupportedWorkout, match="line 3: .*blank line"):
        parse("Main set 2x\n- 1m 300w\nRecovery\n- 30s 100w", "W")


def test_a_workout_read_from_a_file_is_named_after_the_file(tmp_path: Path) -> None:
    file = tmp_path / "Threshold 4x4.txt"
    file.write_text(EXAMPLE)
    assert read(file) == parse(EXAMPLE, "Threshold 4x4")
