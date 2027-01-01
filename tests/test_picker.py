from trainer_app.devices import cps, ftms, hrs
from trainer_app.devices.advertisement import Advertisement
from trainer_app.devices.link import Connected, Looking
from trainer_app.devices.remembered import KnownDevice
from trainer_app.gui.picker import Row, Section, sections
from trainer_app.riding.readings import Source

SUITO = Advertisement("AA:00", "SUITO 123", -60, frozenset({ftms.FTMS_SERVICE, hrs.HEART_RATE_SERVICE}))
KICKR = Advertisement("BB:00", "KICKR CORE", -75, frozenset({ftms.FTMS_SERVICE}))
POLAR = Advertisement("CC:00", "Polar H10", -50, frozenset({hrs.HEART_RATE_SERVICE}))
HEADPHONES = Advertisement("DD:00", "Headphones", -40, frozenset())


def _rows(all_sections: list[Section], source: Source) -> list[Row]:
    return next(section.rows for section in all_sections if section.source is source)


def test_there_is_a_section_for_each_kind_of_device_and_a_sensors_ends_with_none() -> None:
    assert sections([], {}, {}) == [
        Section(Source.TRAINER, "Trainer", []),
        Section(Source.HEART_RATE_STRAP, "Heart rate", [Row(None, "", chosen=True)]),
        Section(Source.POWER_METER, "Power meter", [Row(None, "", chosen=True)]),
    ]


def test_a_section_lists_the_devices_advertising_its_service_with_their_signal() -> None:
    assert _rows(sections([HEADPHONES, SUITO, POLAR, KICKR], {}, {}), Source.TRAINER) == [
        Row(KnownDevice("AA:00", "SUITO 123"), "-60 dBm"),
        Row(KnownDevice("BB:00", "KICKR CORE"), "-75 dBm"),
    ]


def test_the_device_in_use_comes_first_even_when_the_scan_does_not_see_it() -> None:
    in_use = KnownDevice("EE:00", "Assioma")
    meter = Advertisement("FF:00", "Favero", -70, frozenset({cps.CYCLING_POWER_SERVICE}))
    chosen, statuses = {Source.POWER_METER: in_use}, {Source.POWER_METER: Connected("Assioma", "EE:00")}
    assert _rows(sections([meter], chosen, statuses), Source.POWER_METER) == [
        Row(in_use, "in use", chosen=True),
        Row(KnownDevice("FF:00", "Favero"), "-70 dBm"),
        Row(None, ""),
    ]


def test_the_remembered_device_comes_first_while_it_is_looked_for_and_is_listed_once() -> None:
    remembered = KnownDevice("BB:00", "KICKR CORE")
    chosen, statuses = {Source.TRAINER: remembered}, {Source.TRAINER: Looking()}
    assert _rows(sections([SUITO, KICKR], chosen, statuses), Source.TRAINER) == [
        Row(remembered, "remembered, looking", chosen=True),
        Row(KnownDevice("AA:00", "SUITO 123"), "-60 dBm"),
    ]


def test_a_device_advertising_two_services_is_listed_in_both_sections() -> None:
    shown = sections([SUITO], {}, {})
    assert Row(KnownDevice("AA:00", "SUITO 123"), "-60 dBm") in _rows(shown, Source.HEART_RATE_STRAP)
    assert Row(KnownDevice("AA:00", "SUITO 123"), "-60 dBm") in _rows(shown, Source.TRAINER)
