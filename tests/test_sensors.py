import asyncio

import pytest
from fakes import until

from trainer_app.devices import sensors, simulator
from trainer_app.devices.simulator import SimulatedPowerMeter, SimulatedStrap
from trainer_app.riding.readings import Sample


async def test_a_strap_passes_on_each_heart_rate_and_reports_its_battery_level() -> None:
    strap = SimulatedStrap(heart_rate=lambda: 131, battery_percent=85)
    samples: list[Sample] = []
    battery_levels: list[int] = []
    using = asyncio.ensure_future(
        sensors.session(sensors.start_heart_rate, samples.append)(strap, battery_levels.append)
    )
    await until(lambda: battery_levels == [85])
    await strap.send()
    assert samples == [Sample(heart_rate_bpm=131)]
    assert not using.done()  # in use until cancelled
    using.cancel()


async def test_a_sensor_without_a_battery_level_still_passes_on_its_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(simulator, "DATA_PERIOD_S", 0.001)
    strap = SimulatedStrap(heart_rate=lambda: 131, battery_percent=None)
    samples: list[Sample] = []
    battery_levels: list[int] = []
    using = asyncio.ensure_future(
        sensors.session(sensors.start_heart_rate, samples.append)(strap, battery_levels.append)
    )
    sending = asyncio.create_task(strap.ride())
    await until(lambda: samples != [])
    assert (samples[0], battery_levels) == (Sample(heart_rate_bpm=131), [])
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
        Sample(power_w=231, cadence_rpm=0, cadence_age_s=4),
    ]
