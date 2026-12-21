"""Ride an FTMS trainer in ERG or resistance mode from the terminal."""

import argparse
from functools import partial

from trainer_app.simulator import connect_simulated
from trainer_app.trainer import connect_bluetooth
from trainer_app.tui import RideApp


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--name", help="only connect to a trainer whose Bluetooth name contains this (default: any FTMS trainer)"
    )
    parser.add_argument("--address", help="connect to this Bluetooth address instead of scanning")
    parser.add_argument("--demo", action="store_true", help="ride a simulated trainer, without Bluetooth")
    args = parser.parse_args()
    RideApp(connect_simulated if args.demo else partial(connect_bluetooth, args.name, args.address)).run()


if __name__ == "__main__":
    main()
