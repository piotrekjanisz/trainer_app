"""Full-screen app for riding an FTMS trainer in ERG or resistance mode."""

import asyncio
import time
from collections import deque
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen, Screen
from textual.widgets import Digits, Footer, Input, Label, OptionList, Sparkline
from textual.widgets.option_list import Option
from textual.worker import Worker, WorkerCancelled

from trainer_app import ftms, remembered
from trainer_app.bluetooth import Connector, GattClient
from trainer_app.devices import DEVICES, SENSORS, Sensor
from trainer_app.link import Connected, Looking, Retrying, Session, Status, stay_connected
from trainer_app.modes import Erg, Free, Mode, Resistance, describe, nudged
from trainer_app.picker import Advertisement, Row, section
from trainer_app.power_match import Correction, Learning, Level, PowerMatch
from trainer_app.readings import Readings, Sample, Source
from trainer_app.remembered import KnownDevice
from trainer_app.trainer import Trainer
from trainer_app.workout import Workout
from trainer_app.workout_ride import WorkoutRide, clock

RETRY_DELAY_S = 3.0
REDRAW_PERIOD_S = 1.0  # so a reading that goes stale is replaced even when nothing new arrives
POWER_HISTORY_SAMPLES = 240
MATCH_PERIOD_S = 1.0  # power match compares the two sources' power, and a workout moves on, at this pace
CLOCK_PERIOD_S = 0.05  # the workout clocks show each new second this soon; at MATCH_PERIOD_S they would skip some
NO_ERG_WORKOUT = "This trainer does not accept power targets (no ERG over FTMS): set the resistance with r, up and down"


# Passes on each advertisement seen, while it is entered.
Scan = Callable[[Callable[[Advertisement], None]], AbstractAsyncContextManager[None]]


@dataclass(frozen=True)
class Choosing:
    """Devices chosen in the picker and remembered between runs, rather than given up front."""

    remembered: Path  # the file they are remembered in
    connect: Callable[[Source, str], Connector]  # to the device of this kind at this address
    scan: Scan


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
        """A trainer without a status is not chosen yet."""
        lines = [_device_line(source, status) for source, status in statuses.items()]
        if Source.TRAINER not in statuses:
            lines.insert(0, f"○ {DEVICES[Source.TRAINER].label}  not chosen, press d")
        self.query_one(Label).update("\n".join(lines))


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


class _PickerRows(OptionList):
    """Remembers whether the rider has moved the highlight, which the rows then keep on the same device."""

    moved = False

    def action_cursor_up(self) -> None:
        self.moved = True
        super().action_cursor_up()

    def action_cursor_down(self) -> None:
        self.moved = True
        super().action_cursor_down()


class DevicePicker(ModalScreen[None]):
    """One section per kind of device, filled by a scan that runs while the picker is open.

    Enter chooses the highlighted device for its kind, and the picker stays open for the other kinds.
    """

    AUTO_FOCUS = "OptionList"
    DEFAULT_CSS = """
    DevicePicker { align: center middle; }
    DevicePicker OptionList { width: 60; height: auto; max-height: 80%; border: round $primary; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "dismiss", "Close")]

    def __init__(
        self,
        scan: Scan,
        current: Callable[[], Mapping[Source, tuple[KnownDevice, bool]]],
        choose: Callable[[Source, KnownDevice | None], None],
    ) -> None:
        """`current` has, for each kind, the device in use or remembered and whether it is connected."""
        super().__init__()
        self._scan = scan
        self._current = current
        self._choose = choose
        self._seen: dict[str, Advertisement] = {}
        self._rows: dict[str, tuple[Source, Row]] = {}

    def compose(self) -> ComposeResult:
        options = _PickerRows()
        options.border_title = "Choose devices"
        yield options
        yield Footer()

    def on_mount(self) -> None:
        self.show_rows()
        self.run_worker(self._scanning())  # cancelled when the picker closes

    async def _scanning(self) -> None:
        async with self._scan(self._saw):
            await asyncio.Event().wait()

    def _saw(self, advertisement: Advertisement) -> None:
        self._seen[advertisement.address] = advertisement
        self.show_rows()

    def show_rows(self) -> None:
        options = self.query_one(_PickerRows)
        highlighted = options.highlighted_option
        current = self._current()
        self._rows = {}
        shown: list[Option] = []
        for source, description in DEVICES.items():
            shown.append(Option(Text(description.label, style="bold"), disabled=True))
            device, connected = current.get(source, (None, False))
            seen = list(self._seen.values())
            for row in section(description.service, source in SENSORS, device, connected, seen):
                key = f"{source.name}/{'' if row.device is None else row.device.address}"
                self._rows[key] = (source, row)
                name = "None" if row.device is None else row.device.name
                shown.append(Option(f"  {name}  {row.note}".rstrip(), id=key))
        options.clear_options()
        options.add_options(shown)
        if options.moved and highlighted is not None and highlighted.id in self._rows:
            options.highlighted = options.get_option_index(highlighted.id)
        else:
            options.highlighted = next(index for index, option in enumerate(shown) if not option.disabled)

    @on(OptionList.OptionSelected)
    def _picked(self, event: OptionList.OptionSelected) -> None:
        assert event.option.id is not None
        source, row = self._rows[event.option.id]
        self._choose(source, row.device)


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
        Binding("d", "pick_devices", "Devices"),
        Binding("q", "quit", "Quit"),
        Binding("ctrl+c", "quit", show=False, priority=True),
    ]

    def __init__(
        self, devices: Mapping[Source, Connector] | Choosing, workout: Workout | None = None, ftp: int | None = None
    ) -> None:
        """`devices` are chosen in the picker, or given up front: the trainer's connector and one for each sensor.

        `workout` is in watts.
        """
        super().__init__()
        self._choosing: Choosing | None = None
        self._chosen: dict[Source, KnownDevice] = {}  # remembered, and connected to or looked for
        if isinstance(devices, Choosing):
            self._choosing, self._chosen = devices, remembered.load(devices.remembered)
            self._first_connectors = self._connectors(self._chosen)
        else:
            self._first_connectors = dict(devices)
        self._ride = None if workout is None else WorkoutRide(workout, ftp)  # None again once it is over
        self._statuses: dict[Source, Status] = {}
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
        self._connections: dict[Source, Worker[None]] = {}
        self._changing = asyncio.Lock()  # devices change one at a time, in the order they were picked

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
        self._show_devices()
        self.set_interval(REDRAW_PERIOD_S, self._show_metrics)
        self.set_interval(MATCH_PERIOD_S, self._tick)
        clocks = self._ride_screen.query_one("#workout-clocks")
        clocks.set_interval(CLOCK_PERIOD_S, self._show_clocks)  # stops with its widgets
        for source, connector in self._first_connectors.items():
            self._connect(source, connector)
        if self._choosing is not None and Source.TRAINER not in self._chosen:
            self.action_pick_devices()

    @property
    def _ride_screen(self) -> Screen[object]:
        """The ride's own screen, also while the picker is open in front of it."""
        return self.screen_stack[0]

    def _connectors(self, chosen: Mapping[Source, KnownDevice]) -> dict[Source, Connector]:
        assert self._choosing is not None
        return {source: self._choosing.connect(source, device.address) for source, device in chosen.items()}

    def _connect(self, source: Source, connector: Connector) -> None:
        session = self._use_trainer if source is Source.TRAINER else self._use_sensor(source, SENSORS[source])

        def __report(status: Status) -> None:
            self._statuses[source] = status
            self._show_devices()

        self._statuses[source] = Looking()
        self._connections[source] = self.run_worker(
            stay_connected(connector, session, __report, retry_delay_s=RETRY_DELAY_S)
        )
        self._show_devices()

    async def _disconnect(self, source: Source) -> None:
        """Leaves the device's status as it was: the caller replaces or removes it."""
        connection = self._connections.pop(source, None)
        if connection is not None:
            connection.cancel()
            try:
                await connection.wait()
            except WorkerCancelled:
                pass

    def _show_devices(self) -> None:
        if not self.is_running:  # connections still end while the screen is taken down on exit
            return
        self._ride_screen.query_one(DevicePane).show(self._statuses)
        if isinstance(self.screen, DevicePicker):
            self.screen.show_rows()

    def action_pick_devices(self) -> None:
        if self._choosing is None or isinstance(self.screen, DevicePicker):
            return
        self.push_screen(DevicePicker(self._choosing.scan, self._current_devices, self._choose))

    def _current_devices(self) -> dict[Source, tuple[KnownDevice, bool]]:
        return {
            source: (device, isinstance(self._statuses.get(source), Connected))
            for source, device in self._chosen.items()
        }

    def _choose(self, source: Source, device: KnownDevice | None) -> None:
        if self._chosen.get(source) == device:
            return
        if device is None:
            del self._chosen[source]
        else:
            self._chosen[source] = device
        self._remember()
        self.run_worker(self._change_device(source, device))

    def _remember(self) -> None:
        assert self._choosing is not None
        try:
            remembered.save(self._choosing.remembered, self._chosen)
        except OSError as error:
            self.notify(f"Cannot remember the devices: {error}", severity="warning")

    async def _change_device(self, source: Source, device: KnownDevice | None) -> None:
        async with self._changing:
            await self._disconnect(source)
            if source in (Source.TRAINER, Source.POWER_METER):
                self._power_match = PowerMatch(on=self._power_match.on)
                self._show_match()
            if device is None:
                del self._statuses[source]
                self._show_devices()
            else:  # straight from the old device's status to the new one's, never "not chosen" in between
                self._connect(source, self._connectors({source: device})[source])

    async def action_quit(self) -> None:
        """Disconnects before exiting, so the devices are free for the next app."""
        for source in list(self._connections):
            await self._disconnect(source)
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
            self._ride_screen.query_one(TargetInput).ask(Erg)
        elif not self._takes_power_targets:
            self.notify(NO_ERG_WORKOUT, severity="warning")
        else:
            self._ride.follow_in_erg()
            self._follow_ride(rider=True)

    def action_ask_resistance(self) -> None:
        self._ride_screen.query_one(TargetInput).ask(Resistance)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Space only does something, and is only shown, while a workout is running; d only when choosing devices."""
        if action == "toggle_pause":
            return self._ride is not None
        if action == "pick_devices":
            return self._choosing is not None
        return True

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
        entry = self._ride_screen.query_one(TargetInput)
        target = entry.target()
        entry.close()
        if self._ride is not None and isinstance(target, Resistance):
            self._ride.ride_resistance(target.percent)
            self._follow_ride(rider=True)
        elif target is not None:
            self._want(target)

    @on(SampleReceived)
    def _record(self, message: SampleReceived) -> None:
        if not self.is_running:  # samples still arrive while the screen is taken down on exit
            return
        now = time.monotonic()
        self._readings.record(message.source, message.sample, now)
        shown = self._show_metrics()
        meter_sending = self._readings.latest(Source.POWER_METER, now).power_w is not None
        power_source = Source.POWER_METER if meter_sending else Source.TRAINER
        if message.source is power_source and shown.power_w is not None:  # one point per sample of the power shown
            self._power.append(shown.power_w)
            self._ride_screen.query_one(Sparkline).data = list(self._power)

    def _show_metrics(self) -> Sample:
        now = time.monotonic()
        shown = self._readings.shown(now)
        if not self.is_running:  # the timer still fires while the screen is taken down on exit
            return shown
        self._ride_screen.query_one("#power", Metric).show(shown.power_w)
        trainer_power = self._ride_screen.query_one("#trainer-power", Metric)
        trainer_power.display = self._readings.latest(Source.POWER_METER, now).power_w is not None
        trainer_power.show(self._readings.latest(Source.TRAINER, now).power_w)
        self._ride_screen.query_one("#cadence", Metric).show(shown.cadence_rpm)
        self._ride_screen.query_one("#speed", Metric).show(shown.speed_kmh)
        self._ride_screen.query_one("#heart-rate", Metric).show(shown.heart_rate_bpm)
        return shown

    def _tick(self) -> None:
        if not self.is_running:  # the timer still fires while the screen is taken down on exit
            return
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
        metric = self._ride_screen.query_one("#match", Metric)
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
        self._ride_screen.query_one("#target", Label).update(line)
        clocks = self._ride_screen.query_one("#workout-clocks")
        state = self._ride_screen.query_one("#workout-state", Label)
        target = self._ride_screen.query_one("#workout-target", Metric)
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
        interval_left = self._ride_screen.query_one("#interval-left", Metric)
        interval_left.show_text("--" if interval_left_s is None else clock(interval_left_s))
        interval_left.set_class(self._ride.ending_soon(now), "ending")
        self._ride_screen.query_one("#elapsed", Metric).show_text(clock(int(self._ride.elapsed_s(now))))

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
