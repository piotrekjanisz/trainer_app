"""Interactive console for riding an FTMS trainer in ERG or resistance mode."""

import argparse
import asyncio
import sys
import threading
import time
from dataclasses import dataclass, replace

from bleak import BleakClient

from suito_trainer import ftms
from suito_trainer.trainer import Trainer

STATUS_PERIOD_S = 2.0
ERG_STEP_W = 10
RESISTANCE_STEP_PERCENT = 5.0

HELP = """\
  erg <watts>     ERG mode: the trainer holds this power whatever your cadence or gear
  res <percent>   resistance mode: fixed brake level, 0-100% of the trainer's range
  + [n] / - [n]   raise / lower the current target (default 10 W or 5%)
  help            this text
  quit            disconnect and exit"""


@dataclass(frozen=True)
class Free:
    pass


@dataclass(frozen=True)
class Erg:
    watts: int


@dataclass(frozen=True)
class Resistance:
    percent: float


Mode = Free | Erg | Resistance


@dataclass(frozen=True)
class SetMode:
    mode: Erg | Resistance


@dataclass(frozen=True)
class Nudge:
    amount: float | None
    up: bool


@dataclass(frozen=True)
class ShowHelp:
    pass


@dataclass(frozen=True)
class Quit:
    pass


@dataclass(frozen=True)
class Invalid:
    reason: str


Input = SetMode | Nudge | ShowHelp | Quit | Invalid


def parse_input(line: str) -> Input:
    words = line.split()
    if not words:
        return Invalid("type 'help' for commands")
    verb, args = words[0].lower(), words[1:]
    try:
        numbers = [float(a) for a in args]
    except ValueError:
        return Invalid(f"not a number: {' '.join(args)}")
    match verb, numbers:
        case (("erg" | "e"), [watts]):
            return SetMode(Erg(round(watts)))
        case (("res" | "r"), [percent]):
            return SetMode(Resistance(percent))
        case (("+" | "-"), []):
            return Nudge(None, verb == "+")
        case (("+" | "-"), [amount]):
            return Nudge(amount, verb == "+")
        case (("help" | "h" | "?"), []):
            return ShowHelp()
        case (("quit" | "q" | "exit"), []):
            return Quit()
    return Invalid(f"unknown command: {line.strip()}")


def nudged(mode: Mode, nudge: Nudge) -> Erg | Resistance | None:
    sign = 1 if nudge.up else -1
    match mode:
        case Free():
            return None
        case Erg(watts):
            return Erg(watts + sign * round(nudge.amount or ERG_STEP_W))
        case Resistance(percent):
            return Resistance(percent + sign * (nudge.amount or RESISTANCE_STEP_PERCENT))


@dataclass(frozen=True)
class Status:
    data: ftms.IndoorBikeData
    mode: Mode

    def line(self) -> str:
        parts = [
            _format(self.data.power_w, "{:4.0f} W"),
            _format(self.data.cadence_rpm, "{:3.0f} rpm"),
            _format(self.data.speed_kmh, "{:4.1f} km/h"),
        ]
        if self.data.heart_rate_bpm:
            parts.append(f"{self.data.heart_rate_bpm:3.0f} bpm")
        return "  ".join(parts) + f"   [{_describe(self.mode)}]"


def _format(value: float | None, template: str) -> str:
    return "--" if value is None else template.format(value)


def _describe(mode: Mode) -> str:
    match mode:
        case Free():
            return "free ride"
        case Erg(watts):
            return f"ERG {watts} W"
        case Resistance(percent):
            return f"resistance {percent:.0f}%"


class Console:
    def __init__(self) -> None:
        self.status = Status(ftms.IndoorBikeData(), Free())
        self._last_print = 0.0

    def on_data(self, data: ftms.IndoorBikeData) -> None:
        self.status = replace(self.status, data=data)
        now = time.monotonic()
        if now - self._last_print >= STATUS_PERIOD_S:
            self._last_print = now
            print(self.status.line(), flush=True)

    async def apply(self, trainer: Trainer, mode: Erg | Resistance) -> None:
        caps = trainer.capabilities
        match mode:
            case Erg(watts):
                if caps.power is None:
                    print("This trainer does not accept power targets (no ERG over FTMS).")
                    return
                target, result = await trainer.set_power(caps.power, watts)
                applied: Mode = Erg(target)
            case Resistance(percent):
                if caps.resistance is None:
                    print("This trainer does not accept resistance targets over FTMS.")
                    return
                tenths, result = await trainer.set_resistance(caps.resistance, percent)
                applied = Resistance(caps.resistance.percent_of(tenths))
        if result is not ftms.ResultCode.SUCCESS:
            print(f"Trainer rejected {_describe(mode)}: {result.name}")
            return
        self.status = replace(self.status, mode=applied)
        print(f"-> {_describe(applied)}")

    async def run(self, trainer: Trainer) -> None:
        lines = _stdin_lines()
        while True:
            match parse_input(await lines.get()):
                case SetMode(mode):
                    await self.apply(trainer, mode)
                case Nudge() as nudge:
                    target = nudged(self.status.mode, nudge)
                    if target is None:
                        print("Pick a mode first: erg <watts> or res <percent>")
                    else:
                        await self.apply(trainer, target)
                case ShowHelp():
                    print(HELP)
                case Quit():
                    return
                case Invalid(reason):
                    print(reason)


def _stdin_lines() -> asyncio.Queue[str]:
    """Reads stdin on a daemon thread, which unlike asyncio.to_thread does not block exit on Ctrl+C."""
    loop = asyncio.get_running_loop()
    lines: asyncio.Queue[str] = asyncio.Queue()

    def __read() -> None:
        for line in sys.stdin:
            loop.call_soon_threadsafe(lines.put_nowait, line)
        loop.call_soon_threadsafe(lines.put_nowait, "quit")

    threading.Thread(target=__read, daemon=True).start()
    return lines


def _describe_capabilities(trainer: Trainer) -> str:
    power, resistance = trainer.capabilities.power, trainer.capabilities.resistance
    erg = "no" if power is None else f"{power.minimum}-{power.maximum} W"
    res = "no" if resistance is None else f"level {resistance.minimum / 10:g}-{resistance.maximum / 10:g}"
    return f"ERG: {erg}, resistance: {res}"


async def _ride(name: str, address: str | None) -> None:
    target = address or await Trainer.find(name)
    if target is None:
        raise SystemExit(f"No FTMS trainer named like '{name}' found. Is it awake and not paired to another app?")
    console = Console()
    async with BleakClient(target) as client:
        trainer = await Trainer.connect(client, console.on_data)
        print(f"Connected to {client.address}. {_describe_capabilities(trainer)}")
        print(HELP)
        await console.run(trainer)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="SUITO", help="part of the trainer's Bluetooth name (default: SUITO)")
    parser.add_argument("--address", help="connect to this Bluetooth address instead of scanning")
    args = parser.parse_args()
    try:
        asyncio.run(_ride(args.name, args.address))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
