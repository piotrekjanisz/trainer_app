from fakes import strap_ad, trainer_ad

from trainer_app.gui.dialogs import DevicePicker, TargetEntry
from trainer_app.gui.picker import sections
from trainer_app.riding.modes import Erg, Resistance
from trainer_app.riding.readings import Source


def _typed(entry: TargetEntry, *keys: str) -> TargetEntry:
    for key in keys:
        entry = entry.typing(key)
    return entry


def test_only_digits_are_typed_up_to_four_and_backspace_takes_the_last_away() -> None:
    entry = _typed(TargetEntry(Erg, ftp=250), "2", "q", "-", "²", "0", "0")
    assert (entry.typed, entry.target()) == ("200", Erg(200))
    assert _typed(entry, "1", "2").typed == "2001"
    assert entry.erased().typed == "20"
    assert TargetEntry(Erg, ftp=None).erased().typed == ""


def test_nothing_typed_is_no_target() -> None:
    assert TargetEntry(Resistance, ftp=250).target() is None


def test_watts_are_told_as_a_share_of_the_ftp_and_a_resistance_by_its_range() -> None:
    assert _typed(TargetEntry(Erg, ftp=250), *"200").hint == "80% of FTP"
    assert TargetEntry(Erg, ftp=250).hint == ""
    assert _typed(TargetEntry(Erg, ftp=None), *"200").hint == ""
    entry = _typed(TargetEntry(Resistance, ftp=250), *"40")
    assert (entry.hint, entry.unit, entry.target()) == ("0 to 100%", "%", Resistance(40))


SUITO, KICKR = trainer_ad("AA:01", "SUITO"), trainer_ad("AA:02", "KICKR")
POLAR = strap_ad("BB:01", "Polar")


def _highlighted(picker: DevicePicker) -> tuple[Source, str | None]:
    pick = picker.highlighted
    return pick.source, None if pick.device is None else pick.device.name


def test_the_highlight_starts_on_the_first_device_and_moves_over_every_row_to_the_ends() -> None:
    picker = DevicePicker(sections([SUITO, POLAR], {}, {}))
    seen = [_highlighted(picker)]
    for _ in range(4):
        picker = picker.moved(1)
        seen.append(_highlighted(picker))
    assert seen == [
        (Source.TRAINER, "SUITO"),
        (Source.HEART_RATE_STRAP, "Polar"),
        (Source.HEART_RATE_STRAP, None),
        (Source.POWER_METER, None),
        (Source.POWER_METER, None),
    ]
    assert _highlighted(picker.moved(-9)) == (Source.TRAINER, "SUITO")


def test_the_highlight_stays_on_its_device_as_others_appear() -> None:
    picker = DevicePicker(sections([KICKR], {}, {})).moved(1).moved(-1)
    assert _highlighted(picker.showing(sections([SUITO, KICKR], {}, {}))) == (Source.TRAINER, "KICKR")
    assert _highlighted(picker.showing(sections([SUITO], {}, {}))) == (Source.TRAINER, "SUITO")  # it is gone


def test_the_highlight_stays_on_a_device_also_before_the_rider_moves_it() -> None:
    picker = DevicePicker(sections([], {}, {})).showing(sections([POLAR], {}, {}))
    assert _highlighted(picker.showing(sections([SUITO, POLAR], {}, {}))) == (Source.HEART_RATE_STRAP, "Polar")


def test_with_no_device_yet_the_highlight_goes_to_the_first_to_appear() -> None:
    picker = DevicePicker(sections([], {}, {}))
    assert _highlighted(picker) == (Source.HEART_RATE_STRAP, None)
    assert _highlighted(picker.showing(sections([SUITO], {}, {}))) == (Source.TRAINER, "SUITO")
