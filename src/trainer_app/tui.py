"""Full-screen app for riding an FTMS trainer in ERG or resistance mode."""

import asyncio
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from typing import ClassVar, Never

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult, RenderResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen, Screen
from textual.widgets import Digits, Footer, Input, Label, OptionList
from textual.widgets.option_list import Option
from textual.worker import Worker, WorkerCancelled
from textual_hires_canvas import Canvas
from textual_plot import HiResMode, PlotWidget
from textual_plot.axis_formatter import AxisFormatter, NumericAxisFormatter

from trainer_app.devices import DEVICES, SENSORS
from trainer_app.link import Connected, Looking, Retrying, Status
from trainer_app.modes import Erg, Resistance
from trainer_app.picker import Advertisement, Row, section
from trainer_app.power_chart import Chart, Drawing, drawing
from trainer_app.power_match import Correction, Learning, Level
from trainer_app.readings import Source
from trainer_app.ride import Ride
from trainer_app.ride_control import Notice, WorkoutView
from trainer_app.workout_ride import clock

CLOCK_PERIOD_S = 0.05  # the workout clocks show each new second this soon; once a second they would skip some


# Passes on each advertisement seen, while it is entered.
Scan = Callable[[Callable[[Advertisement], None]], AbstractAsyncContextManager[None]]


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

    def show_label(self, label: str) -> None:
        if self._label != label:  # a label redraws, and lays the screen out again, when updated
            self._label = label
            self.query_one(Label).update(label)


class _ClockTicks(AxisFormatter):
    """The ticks the drawing chose, labelled as clocks."""

    def __init__(self, ticks: tuple[float, ...]) -> None:
        self._ticks = ticks

    def get_ticks(self, min_: float, max_: float, max_ticks: int = 8) -> list[float]:
        return list(self._ticks)

    def get_labels_for_ticks(self, ticks: Sequence[float]) -> list[str]:
        return [clock(int(tick)) for tick in ticks]


BRAILLE_FIRST, BRAILLE_LAST = "\u2800", "\u28ff"


class PowerChartView(PlotWidget, can_focus=False):
    """The power chart, redrawn when it changes or the screen is resized. No zoom or pan: the keys are the ride's."""

    TARGET_COLOUR = "grey30"
    POWER_STYLE = "bold yellow"
    NOW_STYLE = "bold red"

    def __init__(self) -> None:
        super().__init__(allow_pan_and_zoom=False)
        self._chart: Chart | None = None
        self.drawn: Drawing | None = None  # as last drawn

    def on_mount(self) -> None:
        super().on_mount()
        self.set_y_formatter(NumericAxisFormatter())
        self.margin_top = 1
        self.margin_bottom = 2
        self.margin_left = 6

    def show(self, chart: Chart) -> None:
        if chart != self._chart:
            self._chart = chart
            self._draw()

    def on_resize(self) -> None:
        self._draw()

    def render(self) -> RenderResult:
        rendered = super().render()
        self._lines_over_targets()
        return rendered

    def _lines_over_targets(self) -> None:
        """Gives the power line and the now line the target's colour behind them where they cross a bar, which they would
        cut a hole in.

        A character holds one colour on another: a line's character replaces the bar's block, which fills it."""
        if self.drawn is None:
            return
        canvas = self.query_one("#plot", Canvas)
        for y in range(canvas.size.height):
            for x in range(canvas.size.width):
                char, style = canvas.get_pixel(x, y)
                is_line = BRAILLE_FIRST <= char <= BRAILLE_LAST or style == self.NOW_STYLE
                if not is_line or " on " in style:
                    continue
                target_w = self.drawn.target_w_at(self.get_coordinate_from_pixel(x, y)[0])
                if target_w is not None and y >= self.get_pixel_from_coordinate(0, target_w)[1]:  # the bar's top row
                    canvas.set_pixel(x, y, char, f"{style} on {self.TARGET_COLOUR}")

    def _draw(self) -> None:
        columns = self.query_one("#plot", Canvas).size.width
        if self._chart is None or columns == 0:
            return
        drawn = self.drawn = drawing(self._chart, columns)
        self.clear()
        self.set_xlimits(drawn.x_min, drawn.x_max)
        self.set_ylimits(0, drawn.y_max)
        self.set_x_formatter(_ClockTicks(drawn.x_ticks))
        if drawn.bars:
            self.bar(
                [bar.x for bar in drawn.bars],
                [bar.watts for bar in drawn.bars],
                width=[bar.width for bar in drawn.bars],
                bar_style=f"{self.TARGET_COLOUR} on {self.TARGET_COLOUR}",  # filled whatever the font's block
                hires_mode=None,  # whole characters, so the line over a bar can take its colour behind it exactly
            )
        for line in drawn.lines:
            xs, ys = zip(*line, strict=True)
            self.plot(xs, ys, line_style=self.POWER_STYLE, hires_mode=HiResMode.BRAILLE)
        if drawn.now is not None:
            self.add_v_line(drawn.now, line_style=self.NOW_STYLE)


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

    def __init__(self, scan: Scan, ride: Ride) -> None:
        super().__init__()
        self._scan = scan
        self._ride = ride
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
        self._rows = {}
        shown: list[Option] = []
        for source, description in DEVICES.items():
            shown.append(Option(Text(description.label, style="bold"), disabled=True))
            device = self._ride.chosen.get(source)
            connected = isinstance(self._ride.statuses.get(source), Connected)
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
        self._ride.choose(source, row.device)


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
    PowerChartView { height: 1fr; min-height: 8; margin: 1 1 0 0; }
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

    def __init__(self, ride: Ride, scan: Scan | None = None) -> None:
        """`scan` is for the device picker, when the ride's devices can be chosen."""
        super().__init__()
        self._ride = ride
        self._scan = scan if ride.can_choose else None
        self._in_workout = ride.view().workout is not None  # as last shown: the footer's keys change when it ends
        self._shown_text: dict[str, str] = {}
        self._ride_worker: Worker[Never] | None = None  # runs the ride, which keeps its devices connected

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
            yield Metric("ELAPSED", "{}", id="elapsed")
        yield Label(id="target")
        yield Label(id="workout-state")
        yield TargetInput()
        yield PowerChartView()
        yield Footer()

    def on_mount(self) -> None:
        self._paint()
        self._show_devices()
        clocks = self._ride_screen.query_one("#workout-clocks")
        clocks.set_interval(CLOCK_PERIOD_S, self._show_clocks)  # stops with its widgets
        self._ride_worker = self.run_worker(self._ride.run(self))
        if Source.TRAINER not in self._ride.chosen:
            self.action_pick_devices()

    @property
    def _ride_screen(self) -> Screen[object]:
        """The ride's own screen, also while the picker is open in front of it."""
        return self.screen_stack[0]

    def ride_changed(self) -> None:
        """For the ride."""
        self._paint()

    def devices_changed(self) -> None:
        """For the ride."""
        self._show_devices()

    def tell(self, notice: Notice) -> None:
        """For the ride."""
        self.notify(notice.text, severity=notice.severity)

    def _show_devices(self) -> None:
        if not self.is_running:  # connections still end while the screen is taken down on exit
            return
        self._ride_screen.query_one(DevicePane).show(self._ride.statuses)
        if isinstance(self.screen, DevicePicker):
            self.screen.show_rows()

    def action_pick_devices(self) -> None:
        if self._scan is None or isinstance(self.screen, DevicePicker):
            return
        self.push_screen(DevicePicker(self._scan, self._ride))

    async def action_quit(self) -> None:
        """Disconnects before exiting, so the devices are free for the next app."""
        if self._ride_worker is not None:
            self._ride_worker.cancel()
            try:
                await self._ride_worker.wait()
            except WorkerCancelled:
                pass
        self.exit()

    def action_nudge(self, up: bool) -> None:
        self._ride.nudge(up)

    def action_ask_erg(self) -> None:
        if self._ride.erg():
            self._ride_screen.query_one(TargetInput).ask(Erg)

    def action_ask_resistance(self) -> None:
        self._ride_screen.query_one(TargetInput).ask(Resistance)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Space only does something, and is only shown, while a workout is running; d only when choosing devices."""
        if action == "toggle_pause":
            return self._in_workout
        if action == "pick_devices":
            return self._scan is not None
        return True

    def action_toggle_pause(self) -> None:
        self._ride.toggle_pause()

    def action_toggle_power_match(self) -> None:
        self._ride.toggle_power_match()

    @on(Input.Submitted)
    def _target_entered(self) -> None:
        entry = self._ride_screen.query_one(TargetInput)
        target = entry.target()
        entry.close()
        if target is not None:
            self._ride.target(target)

    def _paint(self) -> None:
        if not self.is_running:  # samples and timers still arrive while the screen is taken down on exit
            return
        view = self._ride.view()
        screen = self._ride_screen
        screen.query_one("#power", Metric).show(view.shown.power_w)
        trainer_power = screen.query_one("#trainer-power", Metric)
        trainer_power.display = view.show_trainer_power
        trainer_power.show(view.trainer_power_w)
        screen.query_one("#cadence", Metric).show(view.shown.cadence_rpm)
        screen.query_one("#speed", Metric).show(view.shown.speed_kmh)
        screen.query_one("#heart-rate", Metric).show(view.shown.heart_rate_bpm)
        screen.query_one(PowerChartView).show(view.chart)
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
            workout = self._ride.view().workout
            if workout is not None:
                self._show_workout(workout)

    def _show_workout(self, workout: WorkoutView) -> None:
        interval_left = self._ride_screen.query_one("#interval-left", Metric)
        interval_left.show_text(workout.interval_left)
        interval_left.set_class(workout.ending_soon, "ending")
        elapsed = self._ride_screen.query_one("#elapsed", Metric)
        elapsed.show_label(f"ELAPSED OF {workout.duration}")
        elapsed.show_text(workout.elapsed)
