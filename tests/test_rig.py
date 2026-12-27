import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fakes import Nearby, meter_ad, strap_ad, trainer_ad

from trainer_app import remembered, rig
from trainer_app.bluetooth import GattClient
from trainer_app.link import Connected, Looking, Retrying, Session, Status
from trainer_app.readings import Source
from trainer_app.remembered import KnownDevice
from trainer_app.rig import Rig
from trainer_app.simulator import Demo

TRAINER, STRAP, METER = Source.TRAINER, Source.HEART_RATE_STRAP, Source.POWER_METER
SUITO = KnownDevice("AA:01", "SUITO 123")


class Ride:
    """Stands in for the ride: records, in order, the sessions it runs, the swaps it is told of and the statuses shown.

    The statuses are the rig's, each time it says it changed, as the Devices pane would show them.
    """

    def __init__(self, rig: Rig) -> None:
        self._rig = rig
        self.timeline: list[tuple[str, Source] | dict[Source, Status]] = []

    @property
    def events(self) -> list[tuple[str, Source]]:
        """The sessions and swaps, without the statuses shown."""
        return [entry for entry in self.timeline if isinstance(entry, tuple)]

    @property
    def shown(self) -> list[dict[Source, Status]]:
        return [entry for entry in self.timeline if isinstance(entry, dict)]

    def device_swapped(self, source: Source) -> None:
        self.timeline.append(("swapped", source))

    def rig_changed(self) -> None:
        self.timeline.append(dict(self._rig.statuses))

    def session(self, source: Source) -> Session:
        async def __use(client: GattClient, describe_device: Callable[[str], None]) -> None:
            self.timeline.append(("started", source))
            try:
                await asyncio.Event().wait()
            finally:
                self.timeline.append(("ended", source))

        return __use


@asynccontextmanager
async def _running(rig: Rig, ride: Ride) -> AsyncIterator[None]:
    async with asyncio.TaskGroup() as group:
        running = group.create_task(rig.run(swaps=ride, listener=ride, sessions=ride))
        try:
            yield
        finally:
            running.cancel()


async def _until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(2):
        while not condition():
            await asyncio.sleep(0.001)


async def test_a_swap_ends_the_old_session_then_reports_the_swap_then_looks_for_the_new_device(
    tmp_path: Path,
) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {TRAINER: KnownDevice("AA:01", "SUITO 123")})
    nearby = Nearby((trainer_ad("AA:01", "SUITO 123"), Demo().trainer), (trainer_ad("AA:02", "KICKR"), Demo().trainer))
    rig = Rig.remembered(path, nearby.connect)
    ride = Ride(rig)
    async with _running(rig, ride):
        await _until(lambda: isinstance(rig.statuses.get(TRAINER), Connected))
        rig.choose(TRAINER, KnownDevice("AA:02", "KICKR"))
        await _until(lambda: len(ride.events) == 4)
        assert ride.events == [("started", TRAINER), ("ended", TRAINER), ("swapped", TRAINER), ("started", TRAINER)]
        assert nearby.connected == [(TRAINER, "AA:01"), (TRAINER, "AA:02")]
    swap = ride.timeline.index(("swapped", TRAINER))
    before, after = ride.timeline[:swap], ride.timeline[swap + 1 :]
    assert isinstance([entry for entry in before if isinstance(entry, dict)][-1][TRAINER], Connected)  # the old one's
    assert next(entry for entry in after if isinstance(entry, dict))[TRAINER] == Looking()
    assert all(TRAINER in shown for shown in ride.shown)  # never "not chosen"


def _around() -> Nearby:
    demo = Demo()
    return Nearby(
        (trainer_ad("AA:01", "SUITO 123"), demo.trainer),
        (strap_ad("BB:01", "Polar H10"), demo.strap),
        (meter_ad("CC:01", "Assioma"), demo.power_meter),
        (meter_ad("CC:02", "Favero"), demo.power_meter),
    )


async def test_none_for_a_sensor_forgets_it(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {TRAINER: SUITO, STRAP: KnownDevice("BB:01", "Polar H10")})
    rig = Rig.remembered(path, _around().connect)
    ride = Ride(rig)
    async with _running(rig, ride):
        await _until(lambda: isinstance(rig.statuses.get(STRAP), Connected))
        rig.choose(STRAP, None)
        assert remembered.load(path) == {TRAINER: SUITO}  # at once, before the strap is let go
        await _until(lambda: STRAP not in rig.statuses)
        assert ("ended", STRAP) in ride.events
        assert ride.shown[-1].keys() == {TRAINER}


async def test_another_power_meter_is_a_swap(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {TRAINER: SUITO, METER: KnownDevice("CC:01", "Assioma")})
    nearby = _around()
    rig = Rig.remembered(path, nearby.connect)
    ride = Ride(rig)
    async with _running(rig, ride):
        await _until(lambda: isinstance(rig.statuses.get(METER), Connected))
        rig.choose(METER, KnownDevice("CC:02", "Favero"))
        await _until(lambda: ride.events.count(("started", METER)) == 2)
        assert ("swapped", METER) in ride.events
        assert ("ended", TRAINER) not in ride.events
        assert remembered.load(path)[METER] == KnownDevice("CC:02", "Favero")
        assert (METER, "CC:02") in nearby.connected


async def test_picking_the_device_already_chosen_does_nothing(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {TRAINER: SUITO})
    nearby = _around()
    rig = Rig.remembered(path, nearby.connect)
    ride = Ride(rig)
    async with _running(rig, ride):
        await _until(lambda: isinstance(rig.statuses.get(TRAINER), Connected))
        rig.choose(TRAINER, SUITO)
        rig.choose(STRAP, None)
        await asyncio.sleep(0.05)
        assert ride.events == [("started", TRAINER)]
        assert nearby.connected == [(TRAINER, "AA:01")]


def test_the_trainer_can_only_be_replaced(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {TRAINER: SUITO})
    rig = Rig.remembered(path, _around().connect)
    with pytest.raises(ValueError):
        rig.choose(TRAINER, None)
    assert remembered.load(path) == {TRAINER: SUITO}


async def test_a_pick_that_cannot_be_remembered_is_used_with_a_warning(tmp_path: Path) -> None:
    (tmp_path / "not a folder").write_text("")
    nearby = _around()
    rig = Rig.remembered(tmp_path / "not a folder" / "devices.json", nearby.connect)
    ride = Ride(rig)
    async with _running(rig, ride):
        notice = rig.choose(TRAINER, SUITO)
        await _until(lambda: isinstance(rig.statuses.get(TRAINER), Connected))
    assert notice is not None
    assert notice.severity == "warning"
    assert notice.text.startswith("Cannot remember the devices: ")
    assert rig.choose(STRAP, KnownDevice("BB:01", "Polar H10")) is not None


async def test_devices_given_up_front_are_used_and_cannot_be_changed() -> None:
    demo = Demo()
    rig = Rig.fixed({TRAINER: demo.trainer, STRAP: demo.strap})
    ride = Ride(rig)
    async with _running(rig, ride):
        await _until(lambda: all(isinstance(rig.statuses.get(source), Connected) for source in (TRAINER, STRAP)))
        assert not rig.can_choose
        assert rig.chosen == {}
        with pytest.raises(RuntimeError):
            rig.choose(STRAP, None)
        with pytest.raises(RuntimeError):
            rig.choose(TRAINER, SUITO)
        await asyncio.sleep(0.05)
        assert ("swapped", STRAP) not in ride.events


def test_remembered_devices_can_be_chosen(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {TRAINER: SUITO})
    rig = Rig.remembered(path, _around().connect)
    assert rig.can_choose
    assert rig.chosen == {TRAINER: SUITO}


async def test_two_quick_picks_are_both_applied_in_the_order_they_were_made(tmp_path: Path) -> None:
    path = tmp_path / "devices.json"
    remembered.save(path, {TRAINER: SUITO, METER: KnownDevice("CC:01", "Assioma")})
    nearby = _around()
    rig = Rig.remembered(path, nearby.connect)
    ride = Ride(rig)
    async with _running(rig, ride):
        await _until(lambda: isinstance(rig.statuses.get(METER), Connected))
        rig.choose(METER, KnownDevice("CC:02", "Favero"))
        rig.choose(METER, KnownDevice("CC:01", "Assioma"))
        await _until(lambda: ride.events.count(("swapped", METER)) == 2 and ride.events[-1] == ("started", METER))
        assert [address for source, address in nearby.connected if source is METER][-1] == "CC:01"
    assert remembered.load(path)[METER] == KnownDevice("CC:01", "Assioma")


async def test_a_remembered_device_not_around_is_retried_and_never_replaced_by_another_of_its_kind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rig, "RETRY_DELAY_S", 0.01)
    path = tmp_path / "devices.json"
    remembered.save(path, {TRAINER: SUITO, STRAP: KnownDevice("BB:09", "Old strap")})
    nearby = _around()  # with another strap, BB:01
    the_rig = Rig.remembered(path, nearby.connect)
    ride = Ride(the_rig)
    async with _running(the_rig, ride):
        await _until(lambda: nearby.connected.count((STRAP, "BB:09")) >= 2)
        assert {address for source, address in nearby.connected if source is STRAP} == {"BB:09"}
        assert Retrying("BB:09 is not around") in [shown.get(STRAP) for shown in ride.shown]
        assert ("started", STRAP) not in ride.events
