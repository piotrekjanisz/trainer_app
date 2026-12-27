"""Full-screen app for riding an FTMS trainer in ERG or resistance mode."""

import asyncio
import time
from collections import deque
from collections.abc import Callable, Mapping
from typing import ClassVar

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import Digits, Footer, Input, Label, Sparkline
from textual.worker import Worker, WorkerCancelled

from trainer_app import ftms
from trainer_app.bluetooth import Connector, GattClient
from trainer_app.devices import DEVICES, SENSORS, Sensor
from trainer_app.link import Connected, Looking, Retrying, Session, Status, stay_connected
from trainer_app.modes import Erg, Free, Mode, Resistance, describe, nudged
from trainer_app.power_match import Correction, Learning, Level, PowerMatch
from trainer_app.readings import Readings, Sample, Source
from trainer_app.trainer import Trainer
from trainer_app.workout import Workout
from trainer_app.workout_ride import WorkoutRide, clock

RETRY_DELAY_S = 3.0
REDRAW_PERIOD_S = 1.0  # so a reading that goes stale is replaced even when nothing new arrives
POWER_HISTORY_SAMPLES = 240
MATCH_PERIOD_S = 1.0  # power match compares the two sources' power, and a workout moves on, at this pace
CLOCK_PERIOD_S = 0.05  # the workout clocks show each new second this soon; at MATCH_PERIOD_S they would skip some
NO_ERG_WORKOUT = "This trainer does not accept power targets (no ERG over FTMS): set the resistance with r, up and down"


class SampleReceived(Message):
    def __init__(self, source: Source, sample: Sample) -> None:
        super().__init__()
        self.source = source
        self.sample = sample


class DevicePane(Vertical):
    """One line per device, saying where its connection stands."""

    def compose(self) -> ComposeResult:
        self.border_title = "Devices"
        yield Label(markup=False)

    def show(self, statuses: Mapping[Source, Status]) -> None:
        self.query_one(Label).update("\n".join(_device_line(source, status) for source, status in statuses.items()))


def _device_line(source: Source, status: Status) -> str:
    label = DEVICES[source].label
    match status:
        case Looking():
            return f"○ {label}  looking..."
        case Connected(name, address, details):
            return f"● {label}  {name}  {address}  {details}".rstrip()
        case Retrying(reason):
            return f"○ {label}  {reason} - retrying"


class Metric(Vertical):
    def __init__(self, label: str, template: str, id: str) -> None:
        super().__init__(id=id)
        self._label = label
        self._template = template

    def compose(self) -> ComposeResult:
        yield Label(self._label)
        yield Digits("--")

    def show(self, value: float | None) -> None:
        self.show_text("--" if value is None else self._template.format(value))

    def show_text(self, text: str) -> None:
        digits = self.query_one(Digits)
        if digits.value != text:  # the workout clocks ask 20 times a second
            digits.update(text)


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
    #workout-clocks { height: 5; }
    Metric { width: 1fr; height: auto; align-horizontal: center; }
    Metric Label, Metric Digits { width: 100%; text-align: center; }
    Metric Label { color: $text-muted; }
    #power Digits { color: $accent; }
    #trainer-power, #match, #workout-target { display: none; }
    #workout-target.in-target Digits { color: $success; }
    #interval-left.ending Digits { color: $warning; }
    #match.warning Digits { color: $warning; }
    #match.error Digits { color: $error; }
    #target { width: 100%; text-align: center; text-style: bold; }
    #workout-state { width: 100%; text-align: center; color: $text-muted; }
    TargetInput { display: none; width: 30; margin: 0 1; }
    Sparkline { height: 1fr; min-height: 2; max-height: 10; margin: 1; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("up,plus", "nudge(True)", "Harder", key_display="↑"),
        Binding("down,minus", "nudge(False)", "Easier", key_display="↓"),
        Binding("e", "ask_erg", "ERG"),
        Binding("r", "ask_resistance", "Resistance"),
        Binding("space", "toggle_pause", "Pause"),
        Binding("m", "toggle_power_match", "Power match"),
        Binding("q", "quit", "Quit"),
        Binding("ctrl+c", "quit", show=False, priority=True),
    ]

    def __init__(
        self, connectors: Mapping[Source, Connector], workout: Workout | None = None, ftp: int | None = None
    ) -> None:
        """`connectors` has the trainer's, and one for each sensor to use; `workout` is in watts."""
        super().__init__()
        self._ride = None if workout is None else WorkoutRide(workout, ftp)  # None again once it is over
        self._connectors = connectors
        self._statuses: dict[Source, Status] = {source: Looking() for source in connectors}
        self._readings = Readings()
        self._wanted: Mode = Free() if self._ride is None else self._ride.wanted(time.monotonic()) or Free()
        self._ride_wanted = self._wanted  # what the workout last asked for; a clamped target is not asked for again
        self._workout_done = False  # shown until the rider picks a target of their own
        self._confirmed: Mode = Free()  # the wanted mode, once the trainer took it on
        self._sent: Mode = Free()  # what the trainer was last sent: the wanted mode, corrected by power match
        self._power_match = PowerMatch()
        self._resistance_step_percent = 0.0
        self._takes_power_targets = True  # until a trainer that does not has connected
        self._wake = asyncio.Event()
        self._power = deque([0.0] * POWER_HISTORY_SAMPLES, maxlen=POWER_HISTORY_SAMPLES)
        self._connections: list[Worker[None]] = []

    def compose(self) -> ComposeResult:
        yield DevicePane()
        with Horizontal(id="metrics"):
            yield Metric("POWER W", "{:.0f}", id="power")
            yield Metric("TARGET W", "{:.0f}", id="workout-target")
            yield Metric("TRAINER W", "{:.0f}", id="trainer-power")
            yield Metric("MATCH", "{:+.1f}%", id="match")
            yield Metric("CADENCE RPM", "{:.0f}", id="cadence")
            yield Metric("SPEED KM/H", "{:.1f}", id="speed")
            yield Metric("HEART RATE BPM", "{:.0f}", id="heart-rate")
        with Horizontal(id="workout-clocks"):
            yield Metric("INTERVAL LEFT", "{}", id="interval-left")
            total = "" if self._ride is None else f" OF {clock(self._ride.duration_s)}"
            yield Metric(f"ELAPSED{total}", "{}", id="elapsed")
        yield Label(id="target")
        yield Label(id="workout-state")
        yield TargetInput()
        yield Sparkline(self._power)
        yield Footer()

    def on_mount(self) -> None:
        self._show_target()
        self.query_one(DevicePane).show(self._statuses)
        self.set_interval(REDRAW_PERIOD_S, self._show_metrics)
        self.set_interval(MATCH_PERIOD_S, self._tick)
        self.query_one("#workout-clocks").set_interval(CLOCK_PERIOD_S, self._show_clocks)  # stops with its widgets
        for source, connector in self._connectors.items():
            session = self._use_trainer if source is Source.TRAINER else self._use_sensor(source, SENSORS[source])

            def __report(status: Status, source: Source = source) -> None:
                self._statuses[source] = status
                self.query_one(DevicePane).show(self._statuses)

            self._connections.append(
                self.run_worker(stay_connected(connector, session, __report, retry_delay_s=RETRY_DELAY_S))
            )

    async def action_quit(self) -> None:
        """Disconnects before exiting, so the devices are free for the next app."""
        for connection in self._connections:
            connection.cancel()
        for connection in self._connections:
            try:
                await connection.wait()
            except WorkerCancelled:
                pass
        self.exit()

    def action_nudge(self, up: bool) -> None:
        if self._ride is not None:
            self._ride.nudge(up, time.monotonic(), self._resistance_step_percent)
            self._follow_ride(rider=True)
            return
        target = nudged(self._wanted, up, self._resistance_step_percent)
        if target is None:
            self.notify("Pick a mode first: e for ERG, r for resistance", severity="warning")
        else:
            self._want(target)

    def action_ask_erg(self) -> None:
        if self._ride is None:
            self.query_one(TargetInput).ask(Erg)
        elif not self._takes_power_targets:
            self.notify(NO_ERG_WORKOUT, severity="warning")
        else:
            self._ride.follow_in_erg()
            self._follow_ride(rider=True)

    def action_ask_resistance(self) -> None:
        self.query_one(TargetInput).ask(Resistance)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Space only does something, and is only shown, while a workout is running."""
        return self._ride is not None if action == "toggle_pause" else True

    def action_toggle_pause(self) -> None:
        if self._ride is not None:
            self._ride.toggle_pause(time.monotonic())
            self._show_target()

    def action_toggle_power_match(self) -> None:
        self._power_match.toggle()
        self._show_match()
        self._show_target()
        self._wake.set()

    @on(Input.Submitted)
    def _target_entered(self) -> None:
        entry = self.query_one(TargetInput)
        target = entry.target()
        entry.close()
        if self._ride is not None and isinstance(target, Resistance):
            self._ride.ride_resistance(target.percent)
            self._follow_ride(rider=True)
        elif target is not None:
            self._want(target)

    @on(SampleReceived)
    def _record(self, message: SampleReceived) -> None:
        now = time.monotonic()
        self._readings.record(message.source, message.sample, now)
        shown = self._show_metrics()
        meter_sending = self._readings.latest(Source.POWER_METER, now).power_w is not None
        power_source = Source.POWER_METER if meter_sending else Source.TRAINER
        if message.source is power_source and shown.power_w is not None:  # one point per sample of the power shown
            self._power.append(shown.power_w)
            self.query_one(Sparkline).data = list(self._power)

    def _show_metrics(self) -> Sample:
        now = time.monotonic()
        shown = self._readings.shown(now)
        self.query_one("#power", Metric).show(shown.power_w)
        trainer_power = self.query_one("#trainer-power", Metric)
        trainer_power.display = self._readings.latest(Source.POWER_METER, now).power_w is not None
        trainer_power.show(self._readings.latest(Source.TRAINER, now).power_w)
        self.query_one("#cadence", Metric).show(shown.cadence_rpm)
        self.query_one("#speed", Metric).show(shown.speed_kmh)
        self.query_one("#heart-rate", Metric).show(shown.heart_rate_bpm)
        return shown

    def _tick(self) -> None:
        now = time.monotonic()
        meter = self._readings.latest(Source.POWER_METER, now)
        self._power_match.record(now, self._confirmed, self._readings.latest(Source.TRAINER, now), meter)
        if self._ride is not None:
            self._ride.record(now, self._readings.shown(now))
            self._follow_ride()
        self._show_match()
        self._show_target()
        self._wake.set()  # the trainer's corrected target, or the workout's, may have moved

    def _follow_ride(self, rider: bool = False) -> None:
        """Wants what the workout asks for now: whenever it asks for something new, and after any of the rider's keys."""
        assert self._ride is not None
        wanted = self._ride.wanted(time.monotonic())
        if wanted is None:  # the last target stays, and the rider is back in manual control
            self._ride, self._workout_done = None, True
            self.refresh_bindings()
        elif rider or wanted != self._ride_wanted:
            self._wanted = self._ride_wanted = wanted
        self._show_target()
        self._wake.set()

    def _show_match(self) -> None:
        reading = self._power_match.reading()
        metric = self.query_one("#match", Metric)
        metric.display = reading is not None
        match reading:
            case Learning():
                metric.set_classes("")
                metric.show_text("…")
            case Correction(percent, level):
                metric.set_classes(level.name.lower())  # warning and error have their own colour
                metric.show_text(f"{percent:+.1f}%{'!' if level is Level.ERROR else ''}")

    def _show_target(self) -> None:
        matched = " · matched" if isinstance(self._wanted, Erg) and self._power_match.matched else ""
        pending = "" if self._wanted == self._confirmed else " ..."
        if self._ride is not None:
            resistance = f" · {describe(self._wanted)}" if isinstance(self._wanted, Resistance) else ""
            line = f"{self._ride.line(time.monotonic())}{matched}{resistance}"
        elif self._workout_done:
            line = "Workout done"
        else:
            line = f"Target: {describe(self._wanted)}{matched}{pending}"
        self.query_one("#target", Label).update(line)
        clocks = self.query_one("#workout-clocks")
        state = self.query_one("#workout-state", Label)
        target = self.query_one("#workout-target", Metric)
        clocks.display = state.display = target.display = self._ride is not None
        if self._ride is not None:
            now = time.monotonic()
            self._show_clocks()
            state.update(self._ride.states_line(now))
            target.show(self._ride.target_w(now))
            target.set_class(bool(self._ride.in_target(now)), "in-target")

    def _show_clocks(self) -> None:
        if self._ride is None:
            return
        now = time.monotonic()
        interval_left_s = self._ride.interval_left_s(now)
        interval_left = self.query_one("#interval-left", Metric)
        interval_left.show_text("--" if interval_left_s is None else clock(interval_left_s))
        interval_left.set_class(self._ride.ending_soon(now), "ending")
        self.query_one("#elapsed", Metric).show_text(clock(int(self._ride.elapsed_s(now))))

    def _want(self, mode: Mode) -> None:
        self._wanted = mode
        self._workout_done = False
        self._show_target()
        self._wake.set()

    def _receive(self, source: Source) -> Callable[[Sample], None]:
        def __receive(sample: Sample) -> None:
            self.post_message(SampleReceived(source, sample))

        return __receive

    async def _use_trainer(self, client: GattClient, describe_device: Callable[[str], None]) -> None:
        """Keeps the trainer at the wanted target.

        Targets go out one at a time, always the latest, so rapid key presses collapse into few writes.
        """
        receive = self._receive(Source.TRAINER)

        def __on_data(data: ftms.IndoorBikeData) -> None:
            receive(Sample(data.power_w, data.cadence_rpm, data.speed_kmh, data.heart_rate_bpm))

        trainer = await Trainer.connect(client, __on_data)
        resistance = trainer.capabilities.resistance
        self._resistance_step_percent = 0.0 if resistance is None else resistance.step_percent
        self._takes_power_targets = trainer.capabilities.power is not None
        describe_device(_describe_capabilities(trainer))
        if self._ride is not None and self._ride.follows_erg and not self._takes_power_targets:
            self._ride.ride_resistance(self._wanted.percent if isinstance(self._wanted, Resistance) else 0.0)
            self._follow_ride(rider=True)
            self.notify(NO_ERG_WORKOUT, severity="warning")
        try:
            while True:
                self._wake.clear()
                target = self._trainer_target()
                if (self._wanted, target) != (self._confirmed, self._sent):
                    await self._apply(trainer, self._wanted, target)
                await self._wake.wait()
        finally:
            self._confirmed = self._sent = Free()
            self._show_target()

    def _use_sensor(self, source: Source, sensor: Sensor) -> Session:
        async def __use(client: GattClient, describe_device: Callable[[str], None]) -> None:
            battery = await sensor.read(client, self._receive(source))
            describe_device("" if battery is None else f"battery {battery}%")
            await asyncio.Event().wait()

        return __use

    def _trainer_target(self) -> Mode:
        if isinstance(self._wanted, Erg):
            return Erg(self._power_match.target(self._wanted, time.monotonic()))
        return self._wanted

    def _as_wanted(self, applied: Mode) -> Mode:
        """What a target the trainer took on means for the rider: in ERG, the watts the power meter will read."""
        return Erg(self._power_match.wanted_for(applied.watts)) if isinstance(applied, Erg) else applied

    async def _apply(self, trainer: Trainer, wanted: Mode, target: Mode) -> None:
        try:
            applied = await _send(trainer, target)
            self._sent = target
            self._confirmed = wanted if applied == target else self._as_wanted(applied)  # clamped to its range
        except TargetRejected as rejection:
            self.notify(str(rejection), severity="error")
        if self._wanted == wanted:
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
