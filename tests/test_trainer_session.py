import asyncio

import pytest
from fakes import FREE_RIDE, until

from trainer_app.devices.simulator import SimulatedTrainer
from trainer_app.devices.trainer_session import TrainerSession
from trainer_app.riding.modes import Erg, Resistance
from trainer_app.riding.ride_control import Notice, RideControl


class Ride:
    """A ride's control and trainer session, recording what the session tells the app."""

    def __init__(self) -> None:
        self.control = RideControl(0.0, FREE_RIDE)
        self.changes: list[Notice | None] = []
        self.session = TrainerSession(self.control, lambda _: None, self.changes.append, now=lambda: 0.0)

    def want(self, target: Erg) -> None:
        self.control.target(target, 0.0)
        self.session.wake()


@pytest.fixture
def ride() -> Ride:
    return Ride()


async def _connected(ride: Ride, trainer: SimulatedTrainer) -> asyncio.Task[None]:
    using = asyncio.create_task(ride.session.use(trainer, lambda _: None))
    await until(lambda: len(ride.changes) == 2)  # connected, and the free ride's resistance taken on
    return using


async def test_the_wanted_target_goes_out_to_the_trainer(ride: Ride) -> None:
    trainer = SimulatedTrainer()
    using = await _connected(ride, trainer)
    ride.want(Erg(200))
    await until(lambda: trainer.received == [Resistance(0), Erg(200)])
    using.cancel()


async def test_a_trainer_without_erg_refuses_an_erg_target_and_the_rider_is_told(ride: Ride) -> None:
    trainer = SimulatedTrainer(erg=False)
    using = await _connected(ride, trainer)
    ride.want(Erg(200))
    await until(lambda: len(ride.changes) >= 3)
    assert ride.changes[2] == Notice("This trainer does not accept power targets (no ERG over FTMS)", "error")
    assert trainer.received == [Resistance(0)]
    using.cancel()


async def test_a_dropped_trainer_is_lost_to_the_ride_and_the_app_is_told(ride: Ride) -> None:
    using = await _connected(ride, SimulatedTrainer())
    using.cancel()
    await asyncio.gather(using, return_exceptions=True)
    assert ride.changes[-1] is None
    ride.want(Erg(200))  # waking without a trainer is safe
    assert ride.control.next_write(0.0) is None  # nothing to send it to


async def test_a_reconnected_trainer_is_sent_the_wanted_target_again(ride: Ride) -> None:
    first = SimulatedTrainer()
    using = await _connected(ride, first)
    ride.want(Erg(200))
    await until(lambda: first.received == [Resistance(0), Erg(200)])
    using.cancel()
    await asyncio.gather(using, return_exceptions=True)

    second = SimulatedTrainer()
    using = asyncio.create_task(ride.session.use(second, lambda _: None))
    await until(lambda: second.received == [Erg(200)])
    using.cancel()
