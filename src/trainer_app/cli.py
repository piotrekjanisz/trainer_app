"""Ride an FTMS trainer in ERG or resistance mode."""

import argparse
import asyncio
import os
from contextlib import suppress
from functools import partial
from pathlib import Path

from trainer_app.config import ConfigError, config_path, read_settings
from trainer_app.devices.bluetooth import Connector, connect_bluetooth, scan
from trainer_app.devices.devices import DEVICES
from trainer_app.devices.remembered import state_path
from trainer_app.devices.rig import Rig
from trainer_app.devices.simulator import Demo
from trainer_app.gui.window import RideWindow
from trainer_app.ride import Ride
from trainer_app.riding.readings import Source
from trainer_app.riding.scaled_workout import ScaledWorkout
from trainer_app.workouts import intervals_text
from trainer_app.workouts.workout import DEFAULT_RIDE, Workout


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, epilog="Choose the trainer and sensors in the app, with d.")
    parser.add_argument(
        "--demo", action="store_true", help="ride a simulated trainer, strap and power meter, without Bluetooth"
    )
    parser.add_argument(
        "--workout",
        type=Path,
        metavar="FILE",
        help="ride this workout, written in intervals.icu's workout text, rather than a 30-minute free ride",
    )
    return parser.parse_args(argv)


def wanted_workout(argv: list[str] | None = None) -> Path | None:
    workout: Path | None = _arguments(argv).workout
    return workout


def load_workout(path: Path | None, ftp: int | None) -> Workout:
    """The workout in watts, or the default ride without a file; stops the app, saying why, when it cannot be ridden."""
    if path is None:
        return DEFAULT_RIDE
    try:
        return intervals_text.read(path).in_watts(ftp)
    except OSError as error:
        raise SystemExit(f"{path}: cannot be read: {error.strerror}") from None
    except ValueError as error:  # the parser's refusal, or % FTP without an FTP
        raise SystemExit(f"{path}: {error}") from None


def demo_connectors() -> dict[Source, Connector]:
    demo = Demo()
    return {source: device.simulated(demo) for source, device in DEVICES.items()}


def _bluetooth_connector(source: Source, address: str) -> Connector:
    return partial(connect_bluetooth, address)


def main() -> None:
    """Stops before connecting to anything when the config file or the workout cannot be used."""
    windows = os.name == "nt"
    try:
        settings = read_settings(config_path(os.environ, windows))
    except ConfigError as error:
        raise SystemExit(error) from None
    workout = ScaledWorkout(load_workout(wanted_workout(), settings.ftp), settings.ftp)
    arguments = _arguments(None)
    if arguments.demo:  # never reads or writes the remembered devices
        rig = Rig.fixed(demo_connectors())
    else:
        rig = Rig.remembered(state_path(os.environ, windows), _bluetooth_connector)
    ride = Ride(rig, workout)
    with suppress(KeyboardInterrupt):  # Ctrl+C in the terminal quits, once the devices are disconnected
        asyncio.run(RideWindow(ride, scan, settings.ftp).run())


if __name__ == "__main__":
    main()
