"""Full-screen app for riding an FTMS trainer in ERG or resistance mode."""

import asyncio
from collections import deque
from dataclasses import dataclass
from typing import ClassVar

from bleak.exc import BleakError
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import Digits, Footer, Input, Label, Sparkline
from textual.worker import Worker, WorkerCancelled

from trainer_app import ftms
from trainer_app.modes import Erg, Free, Mode, Resistance, describe, nudged
from trainer_app.trainer import Connector, Trainer, TrainerError

RETRY_DELAY_S = 3.0
POWER_HISTORY_SAMPLES = 240


class DataReceived(Message):
    def __init__(self, data: ftms.IndoorBikeData) -> None:
        super().__init__()
        self.data = data


@dataclass(frozen=True)
class ConnectedDevice:
    name: str
    address: str
    details: str


class DevicePane(Vertical):
    """Lists the connected devices, or says what is happening while there are none."""

    def compose(self) -> ComposeResult:
        self.border_title = "Devices"
        yield Label(markup=False)

    def show(self, devices: list[ConnectedDevice]) -> None:
        self._update("\n".join(f"● {device.name}  {device.address}  {device.details}" for device in devices))

    def show_none(self, reason: str) -> None:
        self._update(f"○ {reason}")

    def _update(self, text: str) -> None:
        self.query_one(Label).update(text)


class Metric(Vertical):
    def __init__(self, label: str, template: str, id: str) -> None:
        super().__init__(id=id)
        self._label = label
        self._template = template

    def compose(self) -> ComposeResult:
        yield Label(self._label)
        yield Digits("--")

    def show(self, value: float | None) -> None:
        self.query_one(Digits).update("--" if value is None else self._template.format(value))


class TargetInput(Input):
    """Number entry for a new target; Enter applies it, Escape cancels."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(self) -> None:
        super().__init__(type="integer", max_length=4, valid_empty=True)
        self._mode: type[Erg | Resistance] = Erg

    def ask(self, mode: type[Erg | Resistance]) -> None:
        self._mode = mode
        self.value = ""
        self.placeholder = "ERG target in watts" if mode is Erg else "Resistance, 0-100%"
        self.display = True
        self.screen.set_focus(self)  # unlike focus(), takes effect before the next key press

    def target(self) -> Erg | Resistance | None:
        try:
            number = int(self.value)
        except ValueError:
            return None
        return self._mode(number)

    def close(self) -> None:
        self.display = False
        self.screen.set_focus(None)  # a hidden input would keep swallowing the app's keys

    def action_cancel(self) -> None:
        self.close()


class RideApp(App[None]):
    TITLE = "trainer_app"
    ENABLE_COMMAND_PALETTE = False
    AUTO_FOCUS = None
    CSS = """
    DevicePane { height: auto; padding: 0 1; border: round $primary; }
    DevicePane Label { width: 100%; }
    #metrics { height: 6; margin-top: 1; }
    Metric { width: 1fr; height: auto; align-horizontal: center; }
    Metric Label, Metric Digits { width: 100%; text-align: center; }
    Metric Label { color: $text-muted; }
    #power Digits { color: $accent; }
    #target { width: 100%; text-align: center; text-style: bold; }
    TargetInput { display: none; width: 30; margin: 0 1; }
    Sparkline { height: 1fr; min-height: 2; max-height: 10; margin: 1; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("up,plus", "nudge(True)", "Harder", key_display="↑"),
        Binding("down,minus", "nudge(False)", "Easier", key_display="↓"),
        Binding("e", "ask_erg", "ERG"),
        Binding("r", "ask_resistance", "Resistance"),
        Binding("q", "quit", "Quit"),
        Binding("ctrl+c", "quit", show=False, priority=True),
    ]

    def __init__(self, connector: Connector) -> None:
        super().__init__()
        self._connector = connector
        self._wanted: Mode = Free()
        self._confirmed: Mode = Free()
        self._resistance_step_percent = 0.0
        self._wake = asyncio.Event()
        self._power = deque([0.0] * POWER_HISTORY_SAMPLES, maxlen=POWER_HISTORY_SAMPLES)
        self._connection: Worker[None] | None = None

    def compose(self) -> ComposeResult:
        yield DevicePane()
        with Horizontal(id="metrics"):
            yield Metric("POWER W", "{:.0f}", id="power")
            yield Metric("CADENCE RPM", "{:.0f}", id="cadence")
            yield Metric("SPEED KM/H", "{:.1f}", id="speed")
            yield Metric("HEART RATE BPM", "{:.0f}", id="heart-rate")
        yield Label(id="target")
        yield TargetInput()
        yield Sparkline(self._power)
        yield Footer()

    def on_mount(self) -> None:
        self._show_target()
        self._connection = self._stay_connected()

    async def action_quit(self) -> None:
        """Disconnects before exiting, so the trainer is free for the next app."""
        if self._connection is not None:
            self._connection.cancel()
            try:
                await self._connection.wait()
            except WorkerCancelled:
                pass
        self.exit()

    def action_nudge(self, up: bool) -> None:
        target = nudged(self._wanted, up, self._resistance_step_percent)
        if target is None:
            self.notify("Pick a mode first: e for ERG, r for resistance", severity="warning")
        else:
            self._want(target)

    def action_ask_erg(self) -> None:
        self.query_one(TargetInput).ask(Erg)

    def action_ask_resistance(self) -> None:
        self.query_one(TargetInput).ask(Resistance)

    @on(Input.Submitted)
    def _target_entered(self) -> None:
        entry = self.query_one(TargetInput)
        target = entry.target()
        entry.close()
        if target is not None:
            self._want(target)

    @on(DataReceived)
    def _show_data(self, message: DataReceived) -> None:
        self._show_metrics(message.data)
        if message.data.power_w is not None:
            self._power.append(message.data.power_w)
            self.query_one(Sparkline).data = list(self._power)

    def _show_metrics(self, data: ftms.IndoorBikeData) -> None:
        self.query_one("#power", Metric).show(data.power_w)
        self.query_one("#cadence", Metric).show(data.cadence_rpm)
        self.query_one("#speed", Metric).show(data.speed_kmh)
        # Trainers without a paired strap report 0.
        self.query_one("#heart-rate", Metric).show(data.heart_rate_bpm or None)

    def _show_target(self) -> None:
        pending = "" if self._wanted == self._confirmed else " ..."
        self.query_one("#target", Label).update(f"Target: {describe(self._wanted)}{pending}")

    def _want(self, mode: Mode) -> None:
        self._wanted = mode
        self._show_target()
        self._wake.set()

    @work
    async def _stay_connected(self) -> None:
        while True:
            self.query_one(DevicePane).show_none("Looking for the trainer...")
            try:
                await self._ride()
                problem = "Connection lost"
            except (BleakError, TrainerError, OSError) as error:  # TimeoutError is an OSError
                problem = str(error) or type(error).__name__
            self._confirmed = Free()
            self._show_target()
            self._show_metrics(ftms.IndoorBikeData())
            self.query_one(DevicePane).show_none(f"{problem} - retrying")
            await asyncio.sleep(RETRY_DELAY_S)

    async def _ride(self) -> None:
        """Keeps the trainer at the wanted target until it disconnects.

        Targets go out one at a time, always the latest, so rapid key presses collapse into few writes.
        """
        disconnected = False

        def __on_disconnect() -> None:
            nonlocal disconnected
            disconnected = True
            self._wake.set()

        def __on_data(data: ftms.IndoorBikeData) -> None:
            self.post_message(DataReceived(data))

        async with self._connector(__on_disconnect) as client:
            trainer = await Trainer.connect(client, __on_data)
            resistance = trainer.capabilities.resistance
            self._resistance_step_percent = 0.0 if resistance is None else resistance.step_percent
            self.query_one(DevicePane).show(
                [ConnectedDevice(client.name, client.address, _describe_capabilities(trainer))]
            )
            while not disconnected:
                self._wake.clear()
                if self._wanted != self._confirmed:
                    await self._apply(trainer, self._wanted)
                await self._wake.wait()

    async def _apply(self, trainer: Trainer, mode: Mode) -> None:
        try:
            self._confirmed = await _send(trainer, mode)
        except TargetRejected as rejection:
            self.notify(str(rejection), severity="error")
        if self._wanted == mode:
            self._wanted = self._confirmed
        self._show_target()


class TargetRejected(Exception):
    pass


async def _send(trainer: Trainer, mode: Mode) -> Mode:
    """Returns the mode the trainer took on, which may be clamped to its range."""
    applied: Mode
    match mode:
        case Free():
            return mode
        case Erg(watts):
            power = trainer.capabilities.power
            if power is None:
                raise TargetRejected("This trainer does not accept power targets (no ERG over FTMS)")
            target, result = await trainer.set_power(power, watts)
            applied = Erg(target)
        case Resistance(percent):
            resistance = trainer.capabilities.resistance
            if resistance is None:
                raise TargetRejected("This trainer does not accept resistance targets over FTMS")
            tenths, result = await trainer.set_resistance(resistance, percent)
            applied = Resistance(resistance.percent_of(tenths))
    if result is not ftms.ResultCode.SUCCESS:
        raise TargetRejected(f"Trainer rejected {describe(mode)}: {result.name}")
    return applied


def _describe_capabilities(trainer: Trainer) -> str:
    power, resistance = trainer.capabilities.power, trainer.capabilities.resistance
    erg = "no" if power is None else f"{power.minimum}-{power.maximum} W"
    res = "no" if resistance is None else f"level {resistance.minimum / 10:g}-{resistance.maximum / 10:g}"
    return f"ERG: {erg}, resistance: {res}"
