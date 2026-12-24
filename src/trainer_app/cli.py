"""Ride an FTMS trainer in ERG or resistance mode from the terminal."""

import argparse
import os
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from trainer_app import intervals_text
from trainer_app.bluetooth import Connector, connect_bluetooth
from trainer_app.config import ConfigError, config_path, read_settings
from trainer_app.devices import DEVICES
from trainer_app.readings import Source
from trainer_app.simulator import Demo
from trainer_app.tui import RideApp
from trainer_app.workout import Workout


@dataclass(frozen=True)
class Bluetooth:
    """Without a name or address, the first device advertising the right service."""

    name: str | None = None
    address: str | None = None


@dataclass(frozen=True)
class Simulated:
    pass


def _arguments(argv: list[str] | None) -> argparse.Namespace:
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
    parser.add_argument(
        "--workout", type=Path, metavar="FILE", help="ride this workout, written in intervals.icu's workout text"
    )
    return parser.parse_args(argv)


def wanted_workout(argv: list[str] | None = None) -> Path | None:
    workout: Path | None = _arguments(argv).workout
    return workout


def load_workout(path: Path, ftp: int | None) -> Workout:
    """The workout in watts; stops the app, saying why, when it cannot be ridden."""
    try:
        return intervals_text.read(path).in_watts(ftp)
    except OSError as error:
        raise SystemExit(f"{path}: cannot be read: {error.strerror}") from None
    except ValueError as error:  # the parser's refusal, or % FTP without an FTP
        raise SystemExit(f"{path}: {error}") from None


def wanted_devices(argv: list[str] | None = None) -> dict[Source, Bluetooth | Simulated]:
    args = _arguments(argv)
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
    """Stops before connecting to anything when the config file or the workout cannot be used."""
    try:
        settings = read_settings(config_path(os.environ, windows=os.name == "nt"))
    except ConfigError as error:
        raise SystemExit(error) from None
    path = wanted_workout()
    workout = None if path is None else load_workout(path, settings.ftp)
    RideApp(connectors(wanted_devices()), workout, settings.ftp).run()


if __name__ == "__main__":
    main()
