"""One ride: the one place that wires the rig, the trainer session and the ride control together. No UI here."""

import asyncio
import time
from collections.abc import Callable, Mapping
from typing import Never, Protocol

from trainer_app.devices import sensors
from trainer_app.devices.devices import SENSORS
from trainer_app.devices.link import Session, Status
from trainer_app.devices.remembered import KnownDevice
from trainer_app.devices.rig import Rig
from trainer_app.devices.trainer_session import TrainerSession
from trainer_app.riding.modes import Erg, Resistance
from trainer_app.riding.readings import Sample, Source
from trainer_app.riding.ride_control import Notice, RideControl, View
from trainer_app.workouts.workout import Workout

MATCH_PERIOD_S = 1.0  # power match learns, a workout moves on, and stale readings are replaced, at this pace


class RideListener(Protocol):
    """The front end: paints the ride and shows the rider its notices."""

    def ride_changed(self) -> None:
        """Something in view() may have changed: repaint the ride."""

    def devices_changed(self) -> None:
        """A device's status changed, or a device was swapped: repaint the devices (and an open picker)."""

    def tell(self, notice: Notice) -> None:
        """Show this to the rider. Every notice of the ride comes through here; never called with None."""


class Ride:
    """Keeps the rig's devices connected and the trainer at the wanted target; the front end paints its view and
    passes on the rider's actions.

    Used from the asyncio loop `run` runs on, and its actions only while `run` is going.
    """

    def __init__(
        self,
        rig: Rig,
        workout: Workout | None = None,
        ftp: int | None = None,
        now: Callable[[], float] = time.monotonic,
        tick_s: float = MATCH_PERIOD_S,
    ) -> None:
        """`workout` is in watts."""
        self._rig = rig
        self._now = now
        self._tick_s = tick_s
        self._control = RideControl(now(), workout, ftp)
        self._trainer = TrainerSession(self._control, self._receive(Source.TRAINER), self._trainer_changed, now)
        self._listener: RideListener | None = None

    async def run(self, listener: RideListener) -> Never:
        """Keeps the rig's devices connected and ticks every tick_s. Cancel it to stop: every device is
        disconnected before it returns."""
        self._listener = listener
        async with asyncio.TaskGroup() as group:
            group.create_task(self._rig.run(swaps=self._control, listener=self, sessions=self))
            while True:
                await asyncio.sleep(self._tick_s)
                self._control.tick(self._now())
                self._changed()

    def view(self) -> View:
        return self._control.view(self._now())

    def target(self, mode: Erg | Resistance) -> None:
        """A target the rider typed."""
        self._control.target(mode, self._now())
        self._changed()

    def nudge_power(self, up: bool) -> None:
        """Left and right: the watts in ERG, or during a workout the intensity; nothing when not adjustable."""
        self._control.nudge_power(up, self._now())
        self._changed()

    def nudge_resistance(self, up: bool) -> None:
        """Up and down: the resistance, in resistance mode or a free-ride step; nothing when not adjustable."""
        self._control.nudge_resistance(up, self._now())
        self._changed()

    def erg(self) -> bool:
        """`e`: True when the rider is to be asked for watts; during a workout, follows it in ERG again."""
        answer = self._control.erg(self._now())
        if isinstance(answer, Notice):
            self._tell(answer)
        self._changed()
        return answer is True

    def toggle_pause(self) -> None:
        """Space: pauses the clock, or resumes it."""
        self._control.toggle_pause(self._now())
        self._changed()

    def toggle_power_match(self) -> None:
        self._control.toggle_power_match()
        self._changed()

    def choose(self, source: Source, device: KnownDevice | None) -> None:
        """A pick in the device picker; see `Rig.choose`."""
        self._tell(self._rig.choose(source, device))

    @property
    def can_choose(self) -> bool:
        """Whether the devices can be picked: not for devices given up front."""
        return self._rig.can_choose

    @property
    def chosen(self) -> Mapping[Source, KnownDevice]:
        """The devices picked or remembered."""
        return self._rig.chosen

    @property
    def statuses(self) -> Mapping[Source, Status]:
        """Where each device's connection stands; a trainer missing from it is not chosen."""
        return self._rig.statuses

    def rig_changed(self) -> None:
        """For the rig: wakes the trainer on every call, since a swap is not told apart from a status change.

        After a swap, power match may have started afresh, so the target sent may change. After a mere status change
        the trainer finds nothing new to send, so the wake costs no write.
        """
        self._trainer.wake()
        if self._listener is not None:
            self._listener.devices_changed()
            self._listener.ride_changed()

    def session(self, source: Source) -> Session:
        """For the rig."""
        if source is Source.TRAINER:
            return self._trainer.use
        return sensors.session(SENSORS[source].start, self._receive(source), self._now)

    def _changed(self) -> None:
        """After anything that may change the trainer's target: has the trainer take it on, and repaints."""
        self._trainer.wake()
        if self._listener is not None:
            self._listener.ride_changed()

    def _tell(self, notice: Notice | None) -> None:
        if notice is not None and self._listener is not None:
            self._listener.tell(notice)

    def _trainer_changed(self, notice: Notice | None) -> None:
        """The ride changed through the trainer: on connecting, after a write, or on losing it."""
        self._tell(notice)
        if self._listener is not None:
            self._listener.ride_changed()

    def _receive(self, source: Source) -> Callable[[Sample], None]:
        def __receive(sample: Sample) -> None:
            self._control.record(source, sample, self._now())
            if self._listener is not None:  # a sample never moves the trainer's target, so it never wakes the trainer
                self._listener.ride_changed()

        return __receive
