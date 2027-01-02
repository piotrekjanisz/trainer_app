"""The trainer during a ride: the one place that ties the FTMS trainer to RideControl."""

import asyncio
import time
from collections.abc import Callable

from trainer_app.devices import ftms
from trainer_app.devices.bluetooth import GattClient
from trainer_app.devices.trainer import Trainer
from trainer_app.riding.readings import Sample
from trainer_app.riding.ride_control import Notice, RideControl


class TrainerSession:
    """Keeps the trainer at the ride's wanted target, across connections.

    Built once per ride; each connection, reconnects and swaps included, is a new `use()`. Never two at once.
    """

    def __init__(
        self,
        control: RideControl,
        on_sample: Callable[[Sample], None],
        on_notice: Callable[[Notice], None],
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        """`on_sample` gets each Indoor Bike Data packet; `on_notice` gets what the rider is to be told,
        on connecting or after a write."""
        self._control = control
        self._on_sample = on_sample
        self._on_notice = on_notice
        self._now = now
        self._wake = asyncio.Event()

    def wake(self) -> None:
        """The wanted target may have changed; safe to call while disconnected."""
        self._wake.set()

    async def use(self, client: GattClient, report_battery: Callable[[int], None]) -> None:
        """A link.Session: takes control of the trainer, then sends it the wanted target until cancelled.

        Targets go out one at a time, always the latest, so rapid wakes collapse into few writes. The trainer's battery
        level is never reported: the app shows one for sensors only (ADR 0001).
        """

        def __on_data(data: ftms.IndoorBikeData) -> None:
            self._on_sample(Sample(data.power_w, data.cadence_rpm, data.heart_rate_bpm))

        trainer = await Trainer.connect(client, __on_data)
        self._tell(self._control.trainer_connected(trainer.capabilities, self._now()))
        try:
            while True:
                self._wake.clear()
                while (write := self._control.next_write(self._now())) is not None:
                    applied = await trainer.apply(write.target)
                    self._tell(self._control.write_finished(write, applied))
                await self._wake.wait()
        finally:
            self._control.trainer_lost()

    def _tell(self, notice: Notice | None) -> None:
        if notice is not None:
            self._on_notice(notice)
