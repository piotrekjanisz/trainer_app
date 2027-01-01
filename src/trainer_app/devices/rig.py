"""The rig: the trainer and sensors in use for this ride, each with its status, changed one pick at a time."""

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Never, Protocol

from trainer_app.devices import remembered
from trainer_app.devices.bluetooth import Connector
from trainer_app.devices.link import Looking, Session, Status, stay_connected
from trainer_app.devices.remembered import KnownDevice
from trainer_app.riding.readings import Source
from trainer_app.riding.ride_control import Notice

RETRY_DELAY_S = 3.0


class SwapListener(Protocol):
    """Told when the device of a kind is swapped: the ride decides what a swap resets, the rig only when it happens."""

    def device_swapped(self, source: Source) -> None:
        """The old device of this kind is no longer used, and the new one, if any, is not yet looked for."""


class RigListener(Protocol):
    """Told whenever the statuses may read differently, to show them again."""

    def rig_changed(self) -> None:
        """Called on every status change of any device, and after every swap, once `device_swapped` has been called.

        The two are not told apart: a listener that must act on a swap does so on every call.
        """


class Sessions(Protocol):
    """What the ride does with each device while it is connected; the rig knows nothing of it."""

    def session(self, source: Source) -> Session:
        """How to use a connected device of this kind."""


@dataclass(frozen=True)
class _Remembering:
    path: Path  # devices.json
    connect: Callable[[Source, str], Connector]  # to the device of this kind at this address


class Rig:
    """Picks change it one at a time, in the order they were made, while `run` keeps its devices connected."""

    def __init__(self, devices: _Remembering | Mapping[Source, Connector]) -> None:
        """Built with `Rig.remembered` or `Rig.fixed`.

        A remembered rig connects at start to exactly the devices it has chosen, so every chosen device has a status
        once `run` starts.
        """
        self._remembering: _Remembering | None
        if isinstance(devices, _Remembering):
            self._remembering = devices
            self._chosen = remembered.load(devices.path)
            self._connect_at_start = {
                source: devices.connect(source, device.address) for source, device in self._chosen.items()
            }
        else:
            self._remembering = None
            self._chosen = {}
            self._connect_at_start = dict(devices)
        self._statuses: dict[Source, Status] = {}
        self._picks: asyncio.Queue[tuple[Source, KnownDevice | None]] = asyncio.Queue()

    @classmethod
    def remembered(cls, path: Path, connect: Callable[[Source, str], Connector]) -> Rig:
        """The devices remembered in `path`, connected to by `connect(source, address)`; picks are remembered there."""
        return cls(_Remembering(path, connect))

    @classmethod
    def fixed(cls, connectors: Mapping[Source, Connector]) -> Rig:
        """These devices for the whole ride, such as the demo's: nothing is read or remembered, and nothing picked."""
        return cls(connectors)

    @property
    def can_choose(self) -> bool:
        """Whether picks are taken: not for devices given up front."""
        return self._remembering is not None

    @property
    def chosen(self) -> Mapping[Source, KnownDevice]:
        """The devices picked or remembered, connected to or looked for."""
        return self._chosen

    @property
    def statuses(self) -> Mapping[Source, Status]:
        """Where each device's connection stands, once `run` has started; a trainer missing from it is not chosen."""
        return self._statuses

    def choose(self, source: Source, device: KnownDevice | None) -> Notice | None:
        """Remembers the pick at once, and has `run` swap to it; a warning when it cannot be remembered."""
        if self._remembering is None:
            raise RuntimeError("the devices were given up front, and cannot be changed")
        if source is Source.TRAINER and device is None:
            raise ValueError("the trainer can only be replaced: the ride needs one")
        if self._chosen.get(source) == device:
            return None
        if device is None:
            del self._chosen[source]
        else:
            self._chosen[source] = device
        self._picks.put_nowait((source, device))
        try:
            remembered.save(self._remembering.path, self._chosen)
        except OSError as error:
            return Notice(f"Cannot remember the devices: {error}", "warning")
        return None

    async def run(self, swaps: SwapListener, listener: RigListener, sessions: Sessions) -> Never:
        """Keeps every device connected, and applies the picks one at a time, in order, until cancelled."""
        async with asyncio.TaskGroup() as group:
            connections: dict[Source, asyncio.Task[Never]] = {}

            def __connect(source: Source, connector: Connector) -> None:
                def __report(status: Status) -> None:
                    self._statuses[source] = status
                    listener.rig_changed()

                __report(Looking())
                connections[source] = group.create_task(
                    stay_connected(connector, sessions.session(source), __report, retry_delay_s=RETRY_DELAY_S)
                )

            for source, connector in self._connect_at_start.items():
                __connect(source, connector)
            while True:
                source, device = await self._picks.get()
                connection = connections.pop(source, None)
                if connection is not None:
                    connection.cancel()
                    await asyncio.wait({connection})
                swaps.device_swapped(source)
                if device is None:
                    del self._statuses[source]
                    listener.rig_changed()
                else:  # straight from the old device's status to the new one's, never "not chosen" in between
                    assert self._remembering is not None
                    __connect(source, self._remembering.connect(source, device.address))
