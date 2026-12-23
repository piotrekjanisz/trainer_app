"""Ride an FTMS trainer in ERG or resistance mode from the terminal."""

import argparse
import os
from dataclasses import dataclass
from functools import partial

from trainer_app.bluetooth import Connector, connect_bluetooth
from trainer_app.config import ConfigError, config_path, read_settings
from trainer_app.devices import DEVICES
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
        "--power",
        nargs="?",
        const="",
        metavar="NAME",
        help="also use a power meter: the first one found, or the one whose name contains NAME",
    )
    parser.add_argument("--power-address", help="also use the power meter at this Bluetooth address")
    parser.add_argument(
        "--demo", action="store_true", help="ride a simulated trainer, and simulated sensors, without Bluetooth"
    )
    args = parser.parse_args(argv)
    wanted: dict[Source, Bluetooth | Simulated] = {
        Source.TRAINER: Simulated() if args.demo else Bluetooth(args.name, args.address)
    }
    if args.hr is not None or args.hr_address is not None:
        wanted[Source.HEART_RATE_STRAP] = Simulated() if args.demo else Bluetooth(args.hr or None, args.hr_address)
    if args.power is not None or args.power_address is not None:
        wanted[Source.POWER_METER] = Simulated() if args.demo else Bluetooth(args.power or None, args.power_address)
    return wanted


def connectors(wanted: dict[Source, Bluetooth | Simulated]) -> dict[Source, Connector]:
    demo = Demo()
    chosen: dict[Source, Connector] = {}
    for source, device in wanted.items():
        description = DEVICES[source]
        match device:
            case Simulated():
                chosen[source] = description.simulated(demo)
            case Bluetooth(name, address):
                chosen[source] = partial(connect_bluetooth, description.service, description.kind, name, address)
    return chosen


def main() -> None:
    try:
        read_settings(config_path(os.environ, windows=os.name == "nt"))  # the FTP is used once workouts load (#16)
    except ConfigError as error:
        raise SystemExit(error) from None
    RideApp(connectors(wanted_devices())).run()


if __name__ == "__main__":
    main()
