import asyncio
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from typing import Any, cast

from trainer_app.bluetooth import DeviceNotFound, GattClient
from trainer_app.link import Connected, Looking, Retrying, Status, stay_connected


class Device:
    name = "Strap"
    address = "AA:BB"


class FakeConnector:
    """Hands out a device per connection, and can drop the current one."""

    def __init__(self) -> None:
        self.drop: Callable[[], None] = lambda: None

    @asynccontextmanager
    async def __call__(self, on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        self.drop = on_disconnect
        yield cast(GattClient, Device())


async def _until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(2):
        while not condition():
            await asyncio.sleep(0.001)


async def _running(coroutine: Coroutine[Any, Any, Any], condition: Callable[[], bool]) -> asyncio.Task[Any]:
    task = asyncio.create_task(coroutine)
    await _until(condition)
    return task


async def test_reports_the_device_with_the_details_its_session_gives() -> None:
    statuses: list[Status] = []

    async def session(client: GattClient, describe: Callable[[str], None]) -> None:
        describe("battery 80%")
        await asyncio.Event().wait()

    task = await _running(
        stay_connected(FakeConnector(), session, statuses.append, retry_delay_s=0), lambda: len(statuses) == 3
    )
    task.cancel()
    assert statuses == [Looking(), Connected("Strap", "AA:BB"), Connected("Strap", "AA:BB", "battery 80%")]


async def test_a_dropped_device_ends_its_session_and_is_connected_again() -> None:
    connector = FakeConnector()
    statuses: list[Status] = []
    sessions: list[str] = []

    async def session(client: GattClient, describe: Callable[[str], None]) -> None:
        sessions.append("started")
        try:
            await asyncio.Event().wait()
        finally:
            sessions.append("ended")

    task = await _running(
        stay_connected(connector, session, statuses.append, retry_delay_s=0), lambda: sessions == ["started"]
    )
    connector.drop()
    await _until(lambda: sessions == ["started", "ended", "started"])
    task.cancel()
    assert statuses == [
        Looking(),
        Connected("Strap", "AA:BB"),
        Retrying("Connection lost"),
        Looking(),
        Connected("Strap", "AA:BB"),
    ]


async def test_a_device_that_cannot_be_used_is_retried_with_the_reason() -> None:
    statuses: list[Status] = []

    @asynccontextmanager
    async def __not_found(on_disconnect: Callable[[], None]) -> AsyncIterator[GattClient]:
        raise DeviceNotFound("No heart-rate strap found")
        yield  # pragma: no cover

    task = await _running(
        stay_connected(__not_found, _forever, statuses.append, retry_delay_s=0), lambda: len(statuses) >= 4
    )
    task.cancel()
    assert statuses[:4] == [
        Looking(),
        Retrying("No heart-rate strap found"),
        Looking(),
        Retrying("No heart-rate strap found"),
    ]


async def _forever(client: GattClient, describe: Callable[[str], None]) -> None:
    await asyncio.Event().wait()
