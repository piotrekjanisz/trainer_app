"""Full-screen app for riding an FTMS trainer in ERG or resistance mode."""

import asyncio
import time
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
from trainer_app.modes import Erg, Resistance
from trainer_app.picker import Advertisement, Row, section
from trainer_app.power_match import Correction, Learning, Level
from trainer_app.readings import Sample, Source
from trainer_app.remembered import KnownDevice
from trainer_app.ride_control import Notice, RideControl, WorkoutView
from trainer_app.trainer import Trainer
from trainer_app.workout import Workout
from trainer_app.workout_ride import clock

RETRY_DELAY_S = 3.0
MATCH_PERIOD_S = 1.0  # power match learns, a workout moves on, and stale readings are replaced, at this pace
CLOCK_PERIOD_S = 0.05  # the workout clocks show each new second this soon; at MATCH_PERIOD_S they would skip some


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
        self._workout = workout
        self._control = RideControl(time.monotonic(), workout, ftp)
        self._in_workout = workout is not None  # as last shown: the footer's keys change when it ends
        self._statuses: dict[Source, Status] = {}
        self._wake = asyncio.Event()  # the trainer may have a new target to take on
        self._shown_text: dict[str, str] = {}
        self._shown_graph: tuple[float, ...] = ()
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
            total = "" if self._workout is None else f" OF {clock(self._workout.duration_s)}"
            yield Metric(f"ELAPSED{total}", "{}", id="elapsed")
        yield Label(id="target")
        yield Label(id="workout-state")
        yield TargetInput()
        yield Sparkline(())
        yield Footer()

    def on_mount(self) -> None:
        self._paint()
        self._show_devices()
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
            self._control.device_swapped(source)
            self._changed()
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
        self._tell(self._control.nudge(up, time.monotonic()))
        self._changed()

    def action_ask_erg(self) -> None:
        answer = self._control.erg(time.monotonic())
        if answer is True:
            self._ride_screen.query_one(TargetInput).ask(Erg)
        elif isinstance(answer, Notice):
            self._tell(answer)
        self._changed()

    def action_ask_resistance(self) -> None:
        self._ride_screen.query_one(TargetInput).ask(Resistance)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Space only does something, and is only shown, while a workout is running; d only when choosing devices."""
        if action == "toggle_pause":
            return self._in_workout
        if action == "pick_devices":
            return self._choosing is not None
        return True

    def action_toggle_pause(self) -> None:
        self._control.toggle_pause(time.monotonic())
        self._changed()

    def action_toggle_power_match(self) -> None:
        self._control.toggle_power_match()
        self._changed()

    @on(Input.Submitted)
    def _target_entered(self) -> None:
        entry = self._ride_screen.query_one(TargetInput)
        target = entry.target()
        entry.close()
        if target is not None:
            self._control.target(target, time.monotonic())
            self._changed()

    @on(SampleReceived)
    def _record(self, message: SampleReceived) -> None:
        self._control.record(message.source, message.sample, time.monotonic())
        self._paint()  # a sample never moves the trainer's target, so the trainer is not woken

    def _tick(self) -> None:
        self._control.tick(time.monotonic())
        self._changed()

    def _changed(self) -> None:
        """After anything that may change the trainer's target: shows it, and has the trainer take it on."""
        self._paint()
        self._wake.set()

    def _tell(self, notice: Notice | None) -> None:
        if notice is not None:
            self.notify(notice.text, severity=notice.severity)

    def _paint(self) -> None:
        if not self.is_running:  # samples and timers still arrive while the screen is taken down on exit
            return
        view = self._control.view(time.monotonic())
        screen = self._ride_screen
        screen.query_one("#power", Metric).show(view.shown.power_w)
        trainer_power = screen.query_one("#trainer-power", Metric)
        trainer_power.display = view.show_trainer_power
        trainer_power.show(view.trainer_power_w)
        screen.query_one("#cadence", Metric).show(view.shown.cadence_rpm)
        screen.query_one("#speed", Metric).show(view.shown.speed_kmh)
        screen.query_one("#heart-rate", Metric).show(view.shown.heart_rate_bpm)
        if view.power_graph != self._shown_graph:
            self._shown_graph = view.power_graph
            screen.query_one(Sparkline).data = list(view.power_graph)
        self._show_match(view.match)
        self._show_text("#target", view.target_line)
        clocks = screen.query_one("#workout-clocks")
        state = screen.query_one("#workout-state", Label)
        target = screen.query_one("#workout-target", Metric)
        clocks.display = state.display = target.display = view.workout is not None
        if view.workout is not None:
            self._show_workout(view.workout)
            self._show_text("#workout-state", view.workout.states_line)
            target.show(view.workout.target_w)
            target.set_class(view.workout.in_target, "in-target")
        if (view.workout is not None) != self._in_workout:
            self._in_workout = view.workout is not None
            self.refresh_bindings()

    def _show_text(self, selector: str, text: str) -> None:
        if self._shown_text.get(selector) != text:  # a label redraws, and lays the screen out again, when updated
            self._shown_text[selector] = text
            self._ride_screen.query_one(selector, Label).update(text)

    def _show_match(self, reading: Learning | Correction | None) -> None:
        metric = self._ride_screen.query_one("#match", Metric)
        metric.display = reading is not None
        match reading:
            case Learning():
                metric.set_classes("")
                metric.show_text("…")
            case Correction(percent, level):
                metric.set_classes(level.name.lower())  # warning and error have their own colour
                metric.show_text(f"{percent:+.1f}%{'!' if level is Level.ERROR else ''}")

    def _show_clocks(self) -> None:
        if self._in_workout and self.is_running:
            workout = self._control.view(time.monotonic()).workout
            if workout is not None:
                self._show_workout(workout)

    def _show_workout(self, workout: WorkoutView) -> None:
        interval_left = self._ride_screen.query_one("#interval-left", Metric)
        interval_left.show_text(workout.interval_left)
        interval_left.set_class(workout.ending_soon, "ending")
        self._ride_screen.query_one("#elapsed", Metric).show_text(workout.elapsed)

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
        describe_device(_describe_capabilities(trainer))
        self._tell(self._control.trainer_connected(trainer.capabilities, time.monotonic()))
        self._paint()
        try:
            while True:
                self._wake.clear()
                while (write := self._control.next_write(time.monotonic())) is not None:
                    self._tell(self._control.write_finished(write, await trainer.apply(write.target)))
                    self._paint()
                await self._wake.wait()
        finally:
            self._control.trainer_lost()
            self._paint()

    def _use_sensor(self, source: Source, sensor: Sensor) -> Session:
        async def __use(client: GattClient, describe_device: Callable[[str], None]) -> None:
            battery = await sensor.read(client, self._receive(source))
            describe_device("" if battery is None else f"battery {battery}%")
            await asyncio.Event().wait()

        return __use


def _describe_capabilities(trainer: Trainer) -> str:
    power, resistance = trainer.capabilities.power, trainer.capabilities.resistance
    erg = "no" if power is None else f"{power.minimum}-{power.maximum} W"
    res = "no" if resistance is None else f"level {resistance.minimum / 10:g}-{resistance.maximum / 10:g}"
    return f"ERG: {erg}, resistance: {res}"
