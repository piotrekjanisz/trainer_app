from trainer_app.devices import cps


def test_power_without_optional_fields() -> None:
    assert cps.parse_measurement(bytes.fromhex("0000fa00")).power_w == 250


def test_no_crank_data_unless_flagged() -> None:
    assert cps.parse_measurement(bytes.fromhex("0000fa00")).crank is None


def test_crank_data_after_balance_torque_and_wheel_data() -> None:
    # Flags 0x0035: balance (1 byte), torque (2), wheel revolutions (4) and event time (2), then crank data.
    data = bytes.fromhex("3500c8005034120100000000042a000008")
    assert cps.parse_measurement(data) == cps.Measurement(power_w=200, crank=cps.Crank(revolutions=42, time_1024=2048))


def test_cadence_from_crank_revolutions_between_two_events() -> None:
    cadence = cps.Cadence()
    assert cadence.update(cps.Crank(revolutions=42, time_1024=2048), at=10.0) is None
    assert cadence.update(cps.Crank(revolutions=45, time_1024=4096), at=12.0) == 90


def test_cadence_across_the_wrap_of_revolutions_and_event_time() -> None:
    cadence = cps.Cadence()
    cadence.update(cps.Crank(revolutions=65535, time_1024=64512), at=10.0)
    assert cadence.update(cps.Crank(revolutions=2, time_1024=1024), at=12.0) == 90


def test_repeated_crank_data_keeps_the_cadence_then_means_stopped_after_3_s() -> None:
    cadence = cps.Cadence()
    cadence.update(cps.Crank(revolutions=42, time_1024=2048), at=10.0)
    cadence.update(cps.Crank(revolutions=45, time_1024=4096), at=12.0)
    assert cadence.update(cps.Crank(revolutions=45, time_1024=4096), at=14.9) == 90
    assert cadence.update(cps.Crank(revolutions=45, time_1024=4096), at=15.1) == 0


def test_the_age_of_the_cadence_is_the_time_since_the_last_crank_turn() -> None:
    cadence = cps.Cadence()
    cadence.update(cps.Crank(revolutions=42, time_1024=2048), at=10.0)
    cadence.update(cps.Crank(revolutions=45, time_1024=4096), at=12.0)
    assert cadence.age_s(12.0) == 0
    cadence.update(cps.Crank(revolutions=45, time_1024=4096), at=14.5)
    assert cadence.age_s(14.5) == 2.5
