import pytest

from trainer_app.devices import ftms
from trainer_app.riding.capabilities import PowerRange, ResistanceRange


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (ftms.RequestControl(), "00"),
        (ftms.StartOrResume(), "07"),
        (ftms.SetTargetPower(250), "05fa00"),
        (ftms.SetTargetResistance(450, "sint16"), "04c201"),
        (ftms.SetTargetResistance(45, "uint8"), "042d"),
    ],
)
def test_encode(command: ftms.Command, expected: str) -> None:
    assert ftms.encode(command).hex() == expected


def test_parse_response() -> None:
    assert ftms.ControlResponse.parse(bytes.fromhex("800503")) == ftms.ControlResponse(
        request=ftms.OpCode.SET_TARGET_POWER, result=ftms.ResultCode.INVALID_PARAMETER
    )


def test_target_features_reads_second_word() -> None:
    features = ftms.TargetFeatures.parse(bytes.fromhex("ffffffff08000000"))
    assert features == ftms.TargetFeatures(resistance=False, power=True)


def test_indoor_bike_data_with_speed_cadence_power() -> None:
    data = ftms.IndoorBikeData.parse(bytes.fromhex("44001c0cb400c800"))
    assert data == ftms.IndoorBikeData(speed_kmh=31.0, cadence_rpm=90.0, power_w=200)


def test_indoor_bike_data_skips_fields_it_does_not_name() -> None:
    # More Data set (no speed), total distance, power, heart rate.
    data = ftms.IndoorBikeData.parse(bytes.fromhex("510210270096008c"))
    assert data == ftms.IndoorBikeData(power_w=150, heart_rate_bpm=140)


def test_resistance_range_maps_percent_onto_steps() -> None:
    resistance = ResistanceRange(minimum=0, maximum=200, step=10)
    assert resistance.tenths_at(0) == 0
    assert resistance.tenths_at(42) == 80
    assert resistance.tenths_at(150) == 200
    assert resistance.percent_of(100) == 50


def test_power_range_clamps() -> None:
    power = PowerRange(minimum=0, maximum=900)
    assert power.clamp(1500) == 900
    assert power.clamp(-5) == 0
