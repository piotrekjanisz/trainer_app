import asyncio

import pytest
from fakes import until

from trainer_app.devices.simulator import SimulatedTrainer
from trainer_app.devices.trainer_session import TrainerSession
from trainer_app.riding.modes import Erg
from trainer_app.riding.ride_control import Notice, RideControl


class Ride:
    """A ride's control and trainer session, recording what the session tells the app."""

    def __init__(self) -> None:
        self.control = RideControl(0.0)
        self.notices: list[Notice] = []
        self.session = TrainerSession(self.control, lambda _: None, self.notices.append, now=lambda: 0.0)

    def want(self, target: Erg) -> None:
        self.control.target(target, 0.0)
        self.session.wake()


@pytest.fixture
def ride() -> Ride:
    return Ride()


def _using(ride: Ride, trainer: SimulatedTrainer) -> asyncio.Task[None]:
    return asyncio.create_task(ride.session.use(trainer, lambda _: None))


async def test_the_wanted_target_goes_out_to_the_trainer(ride: Ride) -> None:
    trainer = SimulatedTrainer()
    using = _using(ride, trainer)
    ride.want(Erg(200))
    await until(lambda: trainer.received == [Erg(200)])
    ride.want(Erg(250))
    await until(lambda: trainer.received == [Erg(200), Erg(250)])
    using.cancel()


async def test_a_trainer_without_erg_refuses_an_erg_target_and_the_rider_is_told(ride: Ride) -> None:
    trainer = SimulatedTrainer(erg=False)
    using = _using(ride, trainer)
    ride.want(Erg(200))
    await until(lambda: ride.notices != [])
    assert ride.notices == [Notice("This trainer does not accept power targets (no ERG over FTMS)", "error")]
    assert trainer.received == []
    using.cancel()


async def test_a_dropped_trainer_is_lost_to_the_ride_without_a_notice(ride: Ride) -> None:
    trainer = SimulatedTrainer()
    using = _using(ride, trainer)
    ride.want(Erg(200))
    await until(lambda: trainer.received == [Erg(200)])
    using.cancel()
    await asyncio.gather(using, return_exceptions=True)
    assert ride.notices == []  # its status says so
    ride.want(Erg(250))  # waking without a trainer is safe
    assert ride.control.next_write(0.0) is None  # nothing to send it to


async def test_a_reconnected_trainer_is_sent_the_wanted_target_again(ride: Ride) -> None:
    first = SimulatedTrainer()
    using = _using(ride, first)
    ride.want(Erg(200))
    await until(lambda: first.received == [Erg(200)])
    using.cancel()
    await asyncio.gather(using, return_exceptions=True)

    second = SimulatedTrainer()
    using = _using(ride, second)
    await until(lambda: second.received == [Erg(200)])
    using.cancel()
