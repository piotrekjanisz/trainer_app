from trainer_app import strap
from trainer_app.simulator import SimulatedStrap


async def test_connect_reads_the_battery_and_passes_on_each_heart_rate() -> None:
    device = SimulatedStrap(heart_rate=lambda: 131, battery_percent=85)
    heart_rates: list[int | None] = []
    battery = await strap.connect(device, heart_rates.append)
    await device.send()
    assert (battery, heart_rates) == (85, [131])


async def test_connect_works_with_a_strap_without_a_battery_level() -> None:
    battery = await strap.connect(SimulatedStrap(battery_percent=None), lambda _: None)
    assert battery is None
