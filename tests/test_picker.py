from trainer_app import cps, ftms, hrs
from trainer_app.picker import Advertisement, Row, section
from trainer_app.remembered import KnownDevice

SUITO = Advertisement("AA:00", "SUITO 123", -60, frozenset({ftms.FTMS_SERVICE, hrs.HEART_RATE_SERVICE}))
KICKR = Advertisement("BB:00", "KICKR CORE", -75, frozenset({ftms.FTMS_SERVICE}))
POLAR = Advertisement("CC:00", "Polar H10", -50, frozenset({hrs.HEART_RATE_SERVICE}))
HEADPHONES = Advertisement("DD:00", "Headphones", -40, frozenset())


def test_a_section_lists_the_devices_advertising_its_service_with_their_signal() -> None:
    assert section(ftms.FTMS_SERVICE, False, None, False, [HEADPHONES, SUITO, POLAR, KICKR]) == [
        Row(KnownDevice("AA:00", "SUITO 123"), "-60 dBm"),
        Row(KnownDevice("BB:00", "KICKR CORE"), "-75 dBm"),
    ]


def test_a_sensor_section_ends_with_none() -> None:
    assert section(cps.CYCLING_POWER_SERVICE, True, None, False, []) == [Row(None, "")]


def test_the_device_in_use_comes_first_even_when_the_scan_does_not_see_it() -> None:
    in_use = KnownDevice("EE:00", "Assioma")
    meter = Advertisement("FF:00", "Favero", -70, frozenset({cps.CYCLING_POWER_SERVICE}))
    assert section(cps.CYCLING_POWER_SERVICE, True, in_use, True, [meter]) == [
        Row(in_use, "in use"),
        Row(KnownDevice("FF:00", "Favero"), "-70 dBm"),
        Row(None, ""),
    ]


def test_the_remembered_device_comes_first_while_it_is_looked_for_and_is_listed_once() -> None:
    remembered = KnownDevice("BB:00", "KICKR CORE")
    assert section(ftms.FTMS_SERVICE, False, remembered, False, [SUITO, KICKR]) == [
        Row(remembered, "remembered, looking"),
        Row(KnownDevice("AA:00", "SUITO 123"), "-60 dBm"),
    ]


def test_a_device_advertising_two_services_is_listed_in_both_sections() -> None:
    assert Row(KnownDevice("AA:00", "SUITO 123"), "-60 dBm") in section(
        hrs.HEART_RATE_SERVICE, True, None, False, [SUITO]
    )
    assert Row(KnownDevice("AA:00", "SUITO 123"), "-60 dBm") in section(ftms.FTMS_SERVICE, False, None, False, [SUITO])
