"""Keeping one device connected, and saying where its connection stands."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Never

from bleak.exc import BleakError

from trainer_app.devices.bluetooth import Connector, DeviceError, GattClient


@dataclass(frozen=True)
class Looking:
    pass


@dataclass(frozen=True)
class Connected:
    name: str
    address: str
    battery_percent: int | None = None  # None when the device reports none


@dataclass(frozen=True)
class Retrying:
    reason: str


Status = Looking | Connected | Retrying

# Uses a connected device until cancelled; the second argument reports its battery level, in percent.
Session = Callable[[GattClient, Callable[[int], None]], Awaitable[None]]


async def stay_connected(
    connector: Connector, session: Session, report: Callable[[Status], None], *, retry_delay_s: float
) -> Never:
    """Runs `session` on the device whenever it is connected, reconnecting after a drop or failure, until cancelled."""
    while True:
        report(Looking())
        report(Retrying(await _use_once(connector, session, report)))
        await asyncio.sleep(retry_delay_s)


async def _use_once(connector: Connector, session: Session, report: Callable[[Status], None]) -> str:
    """Says why the connection ended."""
    dropped = asyncio.Event()
    try:
        async with connector(dropped.set) as client:
            report(Connected(client.name, client.address))

            def __report_battery(percent: int) -> None:
                report(Connected(client.name, client.address, percent))

            using = asyncio.ensure_future(session(client, __report_battery))
            watching = asyncio.ensure_future(dropped.wait())
            try:
                await asyncio.wait({using, watching}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                using.cancel()
                watching.cancel()
                await asyncio.gather(using, watching, return_exceptions=True)
            if not using.cancelled():
                using.result()  # raises what ended the session
    except (BleakError, DeviceError, OSError) as error:  # TimeoutError is an OSError
        return str(error) or type(error).__name__
    return "Connection lost"
