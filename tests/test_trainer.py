from collections.abc import Callable

import pytest
from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from trainer_app import ftms
from trainer_app.trainer import NotifyCallback, Trainer, find

RESISTANCE_RANGE = bytes.fromhex("0000c8000a00")  # 0-20.0, step 1.0
POWER_RANGE = bytes.fromhex("000084030100")  # 0-900 W


class FakeTrainer:
    """Answers the control point the way an FTMS trainer does."""

    name = "Fake"
    address = "00:00:00:00:00:00"

    def __init__(self, target_features: int = 0b1100, resistance_encoding: ftms.ResistanceEncoding = "sint16") -> None:
        self._characteristics = {
            ftms.FEATURE: bytes(4) + target_features.to_bytes(4, "little"),
            ftms.SUPPORTED_RESISTANCE_RANGE: RESISTANCE_RANGE,
            ftms.SUPPORTED_POWER_RANGE: POWER_RANGE,
        }
        self._resistance_encoding = resistance_encoding
        self._callbacks: dict[str, NotifyCallback] = {}
        self.written: list[str] = []

    async def read_gatt_char(self, char_specifier: str) -> bytearray:
        return bytearray(self._characteristics[char_specifier])

    async def write_gatt_char(self, char_specifier: str, data: bytes, response: bool) -> None:
        self.written.append(data.hex())
        result = ftms.ResultCode.SUCCESS
        if data[0] == ftms.OpCode.SET_TARGET_RESISTANCE and len(data) != (
            3 if self._resistance_encoding == "sint16" else 2
        ):
            result = ftms.ResultCode.INVALID_PARAMETER
        self._callbacks[ftms.CONTROL_POINT](None, bytearray([ftms.OpCode.RESPONSE, data[0], result]))  # type: ignore[arg-type]

    async def start_notify(self, char_specifier: str, callback: NotifyCallback) -> None:
        self._callbacks[char_specifier] = callback


async def test_connect_takes_control_and_reads_ranges() -> None:
    fake = FakeTrainer()
    trainer = await Trainer.connect(fake, lambda _: None)
    assert fake.written == ["00", "07"]
    assert trainer.capabilities.power == ftms.PowerRange(0, 900)
    assert trainer.capabilities.resistance == ftms.ResistanceRange(0, 200, 10)


async def test_connect_skips_ranges_the_trainer_does_not_offer() -> None:
    trainer = await Trainer.connect(FakeTrainer(target_features=0b1000), lambda _: None)
    assert trainer.capabilities.resistance is None


async def test_set_power_clamps_to_range() -> None:
    fake = FakeTrainer()
    trainer = await Trainer.connect(fake, lambda _: None)
    assert trainer.capabilities.power is not None
    assert await trainer.set_power(trainer.capabilities.power, 1200) == (900, ftms.ResultCode.SUCCESS)
    assert fake.written[-1] == "058403"


@pytest.mark.parametrize("encoding", ["sint16", "uint8"])
async def test_set_resistance_settles_on_the_encoding_the_trainer_accepts(encoding: ftms.ResistanceEncoding) -> None:
    fake = FakeTrainer(resistance_encoding=encoding)
    trainer = await Trainer.connect(fake, lambda _: None)
    resistance = trainer.capabilities.resistance
    assert resistance is not None

    assert await trainer.set_resistance(resistance, 50) == (100, ftms.ResultCode.SUCCESS)
    fake.written.clear()
    assert await trainer.set_resistance(resistance, 50) == (100, ftms.ResultCode.SUCCESS)
    assert fake.written == ["046400" if encoding == "sint16" else "0464"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [(None, "KICKR CORE"), ("suito", "SUITO 123"), ("neo", None)],
)
async def test_find_matches_any_ftms_device_or_the_given_name(
    monkeypatch: pytest.MonkeyPatch, name: str | None, expected: str | None
) -> None:
    nearby = [("Headphones", []), ("KICKR CORE", [ftms.FTMS_SERVICE]), ("SUITO 123", [ftms.FTMS_SERVICE])]

    async def __scan(matches: Callable[[BLEDevice, AdvertisementData], bool], timeout: float) -> BLEDevice | None:
        for local_name, services in nearby:
            device = BLEDevice("00:00:00:00:00:00", local_name, None)
            if matches(device, AdvertisementData(local_name, {}, {}, services, None, -50, ())):
                return device
        return None

    monkeypatch.setattr(BleakScanner, "find_device_by_filter", __scan)
    found = await find(ftms.FTMS_SERVICE, name)
    assert (found and found.name) == expected
