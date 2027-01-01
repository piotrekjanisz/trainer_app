from trainer_app.devices import hrs


def test_heart_rate_in_one_byte() -> None:
    assert hrs.parse_heart_rate(bytes.fromhex("0048")) == 72


def test_heart_rate_in_two_bytes_ignores_rr_intervals() -> None:
    assert hrs.parse_heart_rate(bytes.fromhex("1101010004")) == 257


def test_no_heart_rate_while_the_strap_reports_no_skin_contact() -> None:
    assert hrs.parse_heart_rate(bytes.fromhex("0448")) is None
    assert hrs.parse_heart_rate(bytes.fromhex("0648")) == 72
