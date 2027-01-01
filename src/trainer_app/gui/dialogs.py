"""What the dialogs in front of the ride hold and say. Pure: the window opens them, and passes on keys and clicks."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from trainer_app.gui.picker import Pick, Section
from trainer_app.riding.modes import Erg, Resistance
from trainer_app.workouts.power_zone import percent_of_ftp

MOST_DIGITS = 4


@dataclass(frozen=True)
class TargetEntry:
    """Asks for the watts to hold, or for a resistance."""

    mode: type[Erg | Resistance]
    ftp: int | None
    typed: str = ""

    def typing(self, text: str) -> TargetEntry:
        digit = len(text) == 1 and text in "0123456789"
        return replace(self, typed=self.typed + text) if digit and len(self.typed) < MOST_DIGITS else self

    def erased(self) -> TargetEntry:
        return replace(self, typed=self.typed[:-1])

    def target(self) -> Erg | Resistance | None:
        return self.mode(int(self.typed)) if self.typed else None

    @property
    def title(self) -> str:
        return "Hold a power" if self.mode is Erg else "Set a resistance"

    @property
    def unit(self) -> str:
        return "W" if self.mode is Erg else "%"

    @property
    def hint(self) -> str:
        if self.mode is Resistance:
            return "0 to 100%"
        return f"{percent_of_ftp(int(self.typed), self.ftp)}% of FTP" if self.typed and self.ftp else ""


@dataclass(frozen=True)
class QuitQuestion:
    title: str = "Quit the workout?"


@dataclass(frozen=True)
class DevicePicker:
    """Every device in reach, one of them highlighted."""

    sections: Sequence[Section]
    moved_to: Pick | None = (
        None  # by the rider, or the first device there was; until then the highlight is on the first row
    )

    @property
    def picks(self) -> list[Pick]:
        """One for each row."""
        return [Pick(section.source, row.device) for section in self.sections for row in section.rows]

    @property
    def highlighted(self) -> Pick:
        """The first one too when the rider's is gone; there always is one, as a sensor can be none."""
        return self.picks[self._index()]

    def moved(self, rows: int) -> DevicePicker:
        picks = self.picks
        return replace(self, moved_to=picks[max(0, min(len(picks) - 1, self._index() + rows))])

    def showing(self, sections: Sequence[Section]) -> DevicePicker:
        """The highlight stays on its device. On a row without one, it goes to the first device to appear."""
        on_a_device = self.moved_to is None and self.highlighted.device is not None
        return replace(self, sections=sections, moved_to=self.highlighted if on_a_device else self.moved_to)

    def _index(self) -> int:
        """Told apart by address, as a device's name may come later."""
        return next((index for index, pick in enumerate(self.picks) if _key(pick) == _key(self.moved_to)), 0)


type Dialog = TargetEntry | QuitQuestion | DevicePicker


def _key(pick: Pick | None) -> object:
    return pick and (pick.source, pick.device and pick.device.address)
