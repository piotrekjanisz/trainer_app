"""Power zones: how hard some watts are for the rider, from their share of the rider's FTP."""

from enum import Enum


class Zone(Enum):
    Z1 = 1
    Z2 = 2
    Z3 = 3
    Z4 = 4
    Z5 = 5
    Z6 = 6
    Z7 = 7

    @classmethod
    def of(cls, watts: int, ftp: int) -> Zone:
        """Judged on the whole percentage, so that a zone never disagrees with the % FTP on screen."""
        percent = percent_of_ftp(watts, ftp)
        return next((zone for zone, limit in _UP_TO_PERCENT.items() if percent <= limit), cls.Z7)


_UP_TO_PERCENT = {Zone.Z1: 55, Zone.Z2: 75, Zone.Z3: 90, Zone.Z4: 105, Zone.Z5: 120, Zone.Z6: 150}


def percent_of_ftp(watts: int, ftp: int) -> int:
    return round(watts / ftp * 100)
