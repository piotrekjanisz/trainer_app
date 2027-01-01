import pytest

from trainer_app.devices import ftms
from trainer_app.devices.bluetooth import NotifyCallback
from trainer_app.devices.trainer import Trainer
from trainer_app.riding.capabilities import PowerRange, Rejected, ResistanceRange
from trainer_app.riding.modes import Erg, Free, Resistance

RESISTANCE_RANGE = bytes.fromhex("0000c8000a00")  # 0-20.0, step 1.0
POWER_RANGE = bytes.fromhex("000084030100")  # 0-900 W


class FakeTrainer:
    """Answers the control point the way an FTMS trainer does."""

    name = "Fake"
    address = "00:00:00:00:00:00"

    def __init__(
        self,
        target_features: int = 0b1100,
        resistance_encoding: ftms.ResistanceEncoding = "sint16",
        failing: ftms.OpCode | None = None,
    ) -> None:
        self._characteristics = {
            ftms.FEATURE: bytes(4) + target_features.to_bytes(4, "little"),
            ftms.SUPPORTED_RESISTANCE_RANGE: RESISTANCE_RANGE,
            ftms.SUPPORTED_POWER_RANGE: POWER_RANGE,
        }
        self._resistance_encoding = resistance_encoding
        self._failing = failing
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
        if data[0] == self._failing:
            result = ftms.ResultCode.FAILED
        self._callbacks[ftms.CONTROL_POINT](None, bytearray([ftms.OpCode.RESPONSE, data[0], result]))  # type: ignore[arg-type]

    async def start_notify(self, char_specifier: str, callback: NotifyCallback) -> None:
        self._callbacks[char_specifier] = callback


async def test_connect_takes_control_and_reads_ranges() -> None:
    fake = FakeTrainer()
    trainer = await Trainer.connect(fake, lambda _: None)
    assert fake.written == ["00", "07"]
    assert trainer.capabilities.power == PowerRange(0, 900)
    assert trainer.capabilities.resistance == ResistanceRange(0, 200, 10)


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


async def test_apply_sends_a_target_and_says_what_the_trainer_took_on() -> None:
    fake = FakeTrainer()
    trainer = await Trainer.connect(fake, lambda _: None)
    assert await trainer.apply(Erg(1200)) == Erg(900)
    resistance = await trainer.apply(Resistance(53))
    assert isinstance(resistance, Resistance)
    assert resistance.percent == pytest.approx(55)  # the nearest whole level, in steps of 1.0
    fake.written.clear()
    assert await trainer.apply(Free()) == Free()
    assert fake.written == []


@pytest.mark.parametrize(
    ("target_features", "target", "reason"),
    [
        (0b0100, Erg(200), "This trainer does not accept power targets (no ERG over FTMS)"),
        (0b1000, Resistance(40), "This trainer does not accept resistance targets over FTMS"),
    ],
)
async def test_apply_rejects_a_kind_of_target_the_trainer_does_not_take(
    target_features: int, target: Erg | Resistance, reason: str
) -> None:
    fake = FakeTrainer(target_features)
    trainer = await Trainer.connect(fake, lambda _: None)
    assert await trainer.apply(target) == Rejected(reason)
    assert fake.written == ["00", "07"]


async def test_apply_passes_on_a_trainer_refusing_a_target() -> None:
    trainer = await Trainer.connect(FakeTrainer(failing=ftms.OpCode.SET_TARGET_POWER), lambda _: None)
    assert await trainer.apply(Erg(200)) == Rejected("Trainer rejected ERG 200 W: FAILED")
