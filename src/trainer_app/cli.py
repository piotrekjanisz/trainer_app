"""Ride an FTMS trainer in ERG or resistance mode from the terminal."""

import argparse
from dataclasses import dataclass
from functools import partial

from trainer_app import ftms, hrs
from trainer_app.bluetooth import Connector, connect_bluetooth
from trainer_app.readings import Source
from trainer_app.simulator import Demo
from trainer_app.tui import RideApp


@dataclass(frozen=True)
class Bluetooth:
    """Without a name or address, the first device advertising the right service."""

    name: str | None = None
    address: str | None = None


@dataclass(frozen=True)
class Simulated:
    pass


def wanted_devices(argv: list[str] | None = None) -> dict[Source, Bluetooth | Simulated]:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--name", help="only connect to a trainer whose Bluetooth name contains this (default: any FTMS trainer)"
    )
    parser.add_argument("--address", help="connect to this Bluetooth address instead of scanning")
    parser.add_argument(
        "--hr",
        nargs="?",
        const="",
        metavar="NAME",
        help="also use a heart-rate strap: the first one found, or the one whose name contains NAME",
    )
    parser.add_argument("--hr-address", help="also use the heart-rate strap at this Bluetooth address")
    parser.add_argument(
        "--demo", action="store_true", help="ride a simulated trainer, and simulated sensors, without Bluetooth"
    )
    args = parser.parse_args(argv)
    wanted: dict[Source, Bluetooth | Simulated] = {
        Source.TRAINER: Simulated() if args.demo else Bluetooth(args.name, args.address)
    }
    if args.hr is not None or args.hr_address is not None:
        wanted[Source.HEART_RATE_STRAP] = Simulated() if args.demo else Bluetooth(args.hr or None, args.hr_address)
    return wanted


_BLUETOOTH = {
    Source.TRAINER: (ftms.FTMS_SERVICE, "FTMS trainer"),
    Source.HEART_RATE_STRAP: (hrs.HEART_RATE_SERVICE, "heart-rate strap"),
}


def _connectors(wanted: dict[Source, Bluetooth | Simulated]) -> dict[Source, Connector]:
    demo = Demo()
    simulated: dict[Source, Connector] = {Source.TRAINER: demo.trainer, Source.HEART_RATE_STRAP: demo.strap}
    connectors: dict[Source, Connector] = {}
    for source, device in wanted.items():
        match device:
            case Simulated():
                connectors[source] = simulated[source]
            case Bluetooth(name, address):
                connectors[source] = partial(connect_bluetooth, *_BLUETOOTH[source], name, address)
    return connectors


def main() -> None:
    RideApp(_connectors(wanted_devices())).run()


if __name__ == "__main__":
    main()
