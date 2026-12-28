import asyncio
from collections.abc import Callable

import pytest

from trainer_app import sensors, simulator
from trainer_app.readings import Sample
from trainer_app.simulator import SimulatedPowerMeter, SimulatedStrap


async def _until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(2):
        while not condition():
            await asyncio.sleep(0.001)


async def test_a_strap_passes_on_each_heart_rate_and_its_battery_is_shown() -> None:
    strap = SimulatedStrap(heart_rate=lambda: 131, battery_percent=85)
    samples: list[Sample] = []
    details: list[str] = []
    using = asyncio.ensure_future(sensors.session(sensors.start_heart_rate, samples.append)(strap, details.append))
    await _until(lambda: details == ["battery 85%"])
    await strap.send()
    assert samples == [Sample(heart_rate_bpm=131)]
    assert not using.done()  # in use until cancelled
    using.cancel()


async def test_a_sensor_without_a_battery_level_still_passes_on_its_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.001)
    strap = SimulatedStrap(heart_rate=lambda: 131, battery_percent=None)
    samples: list[Sample] = []
    details: list[str] = []
    using = asyncio.ensure_future(sensors.session(sensors.start_heart_rate, samples.append)(strap, details.append))
    sending = asyncio.create_task(strap.ride())
    await _until(lambda: samples != [])
    assert (samples[0], details) == (Sample(heart_rate_bpm=131), [])
    using.cancel()
    sending.cancel()


async def test_a_power_meter_passes_on_power_and_cadence_timed_by_the_clock_it_is_given() -> None:
    clock = 100.0
    meter = SimulatedPowerMeter(power=lambda: 231, cadence_rpm=60)
    samples: list[Sample] = []
    await sensors.start_power_meter(meter, samples.append, lambda: clock)
    meter.send(1.0)
    meter.send(1.0)  # one crank revolution a second
    clock += 4.0
    meter.send(0.0)  # no revolution since, for longer than the rider takes to pedal one
    assert samples == [
        Sample(power_w=231, cadence_rpm=None),  # two crank events are needed for a cadence
        Sample(power_w=231, cadence_rpm=60),
        Sample(power_w=231, cadence_rpm=0),
    ]
