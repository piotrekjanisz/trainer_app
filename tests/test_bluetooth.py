import re
from collections.abc import Callable

import pytest
from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from trainer_app import ftms, hrs
from trainer_app.bluetooth import DeviceNotFound, connect_bluetooth, find

NEARBY = [("Headphones", []), ("KICKR CORE", [ftms.FTMS_SERVICE]), ("SUITO 123", [ftms.FTMS_SERVICE])]


@pytest.fixture(autouse=True)
def _nearby(monkeypatch: pytest.MonkeyPatch) -> None:
    async def __scan(matches: Callable[[BLEDevice, AdvertisementData], bool], timeout: float) -> BLEDevice | None:
        for local_name, services in NEARBY:
            device = BLEDevice("00:00:00:00:00:00", local_name, None)
            if matches(device, AdvertisementData(local_name, {}, {}, services, None, -50, ())):
                return device
        return None

    monkeypatch.setattr(BleakScanner, "find_device_by_filter", __scan)


@pytest.mark.parametrize(
    ("name", "expected"),
    [(None, "KICKR CORE"), ("suito", "SUITO 123"), ("neo", None)],
)
async def test_find_matches_any_device_with_the_service_or_the_given_name(
    name: str | None, expected: str | None
) -> None:
    found = await find(ftms.FTMS_SERVICE, name)
    assert (found and found.name) == expected


@pytest.mark.parametrize(
    ("name", "message"),
    [
        (None, "No heart-rate strap found. Is it awake and not paired to another app?"),
        ("Polar", "No heart-rate strap named like 'Polar' found. Is it awake and not paired to another app?"),
    ],
)
async def test_a_missing_device_is_reported_by_what_it_is(name: str | None, message: str) -> None:
    with pytest.raises(DeviceNotFound, match=f"^{re.escape(message)}$"):
        async with connect_bluetooth(hrs.HEART_RATE_SERVICE, "heart-rate strap", name, None, lambda: None):
            pass
