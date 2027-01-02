# trainer_app

Ride any Bluetooth FTMS smart trainer in two modes:

- **ERG**: the trainer holds a target power whatever your cadence or gear.
- **Resistance**: a fixed brake level, given as 0-100% of the range the trainer reports.

## Run

With [uv](https://docs.astral.sh/uv/) installed:

```sh
uv run trainer_app                          # a 30-minute free ride; lets you choose your devices the first time
uv run trainer_app --demo                   # simulated trainer, strap and power meter, no Bluetooth needed
uv run trainer_app --workout threshold.txt  # ride a workout (see Workouts below)
```

### Choosing devices

The first time, the app opens the **device picker**: one section each for the trainer, a heart-rate strap and a power
meter, filled live with the devices nearby that advertise that kind (name and signal strength). A device advertising
two kinds, such as a trainer that also broadcasts heart rate, is listed in both. Up and down move, Enter picks the
highlighted device for its kind, as does a click (the picker stays open for the other kinds), and Esc closes it. Sensors are optional:
their **None** row means none of that kind. Only the trainer is needed to ride; with Esc and no trainer picked, the
top of the screen reads `Not chosen`.

The app remembers what you pick, by Bluetooth address, and connects to it at every start without asking. A remembered
device that is not around is retried until it shows up, with its status at the top of the screen; the app never takes
another device of the same kind instead. Press `d`, or the devices at the top, at any time, mid-ride included, to change devices: the ride carries
on behind the picker, the trainer keeps its target, and the new device takes over without a restart (a new trainer is
sent your current target). Choosing **None** disconnects a sensor and forgets it. The scan only runs while the picker
is open, and devices in use usually stop advertising, so the one in use (or remembered) is always the first row of its
section, marked `in use` or `remembered, looking`.

They are remembered in `devices.json`, which the app writes and you need not touch:
`$XDG_STATE_HOME/trainer_app/` (`~/.local/state/trainer_app/` when `XDG_STATE_HOME` is not set), or
`%LOCALAPPDATA%\trainer_app\` on Windows. If it is missing or broken the app simply asks again. `--demo` never reads
or writes it, and has no picker.

A heart-rate strap's reading replaces the trainer's. If the strap sends nothing for 3 s, the app shows the trainer's
heart rate again while it reconnects; the trainer keeps holding your target either way.

A power meter works the same way for power and cadence: the gauge shows its watts, with the trainer's own under it, and
the cadence comes from its crank data (or the trainer's, if it sends none).

With a power meter sending, ERG holds your watts as the power meter reads them (power match). The app learns how far
the two read apart (power meter W ÷ trainer W over the last 3 minutes of steady riding at 40 rpm or more) and sends the
trainer the wanted watts corrected by that ratio. For the first minute of a ride ERG holds the trainer's watts, then
the correction is applied; after that it follows drift as the trainer warms up, by at most 1% every 30 s. Match,
at the foot of the gauge, shows the correction (`+3.1%`, `Learning…`, or `Off`): with a warning from 10% apart, and an
error beyond 15%, when the app stops following the power meter until it reads within 15% again. If the power meter drops out, the trainer keeps its last
corrected target. Each ride starts learning afresh, and so does picking another trainer or power meter. In the demo, the trainer drifts from 2% to 6% above the power meter
over the first 15 minutes.

## Config file

Your own settings live in `config.ini`, which you write by hand (the app never creates or changes it):

- `$XDG_CONFIG_HOME/trainer_app/config.ini`, or `~/.config/trainer_app/config.ini` when `XDG_CONFIG_HOME` is not set
- `%APPDATA%\trainer_app\config.ini` on Windows (including Windows Python run from WSL2)

For now it holds your FTP, in watts, which workouts with % FTP targets need:

```ini
[rider]
ftp = 250
```

Without the file, or without `ftp`, the app runs as usual. If the file is there but cannot be read (not INI, or `ftp`
not a positive whole number), the app stops at start and says what is wrong.

`uv tool install .` makes `trainer_app` available everywhere. WSL2 has no Bluetooth: there, install it with Windows
Python instead, running `uv tool install <\\wsl.localhost path to this directory>` from PowerShell.

Close Zwift, MyETraining and other apps first: an FTMS trainer gives control to one app at a time.

### The default ride

Without `--workout` you ride `Free ride`: 30 minutes without a target, which then goes on in 5-minute
[Extensions](#workouts) for as long as you like. It starts in resistance mode at 0%, and you are in **manual control**:
up and down change the resistance, `r` asks for one, and `e` asks for watts, which the trainer then holds in ERG. A trainer
without resistance control has no target until you type watts.

### The screen

The gauge shows your power against the target, which is always at twelve o'clock: the needle, its colour and the words
(`On target`, `12 W under`) follow the last 3 s, and the large digits the latest reading. The green band between the two lines is ±5%, and the
ends of the arc are 40% off. On the right are cadence and heart rate; at the top each device, with its battery
when it reports one, or why it dropped. If the trainer drops, the app reconnects and restores your target.

The strip along the bottom is the whole ride: the power ridden, over the workout's steps in the colours of their power
zones (which need your FTP). It grows by 5 minutes each time you reach its end.

The clock starts on your first pedal stroke. It stops by itself 3 s after your cadence drops under 20 rpm, and goes on
when you pedal. `space` pauses it: press it again to go on, or stop pedalling for 3 s and start again. It also resumes a
clock that stopped by itself. While the clock is stopped, a bright label under the time says how to go on. The trainer keeps its target meanwhile.

In a step without a target, such as the default ride:

| Key | |
|---|---|
| `e` | ERG: type the watts, Enter |
| `r` | resistance: type the percentage of the trainer's range, Enter |
| left / right | power: +-5 W in ERG |
| up / down | resistance: +-1% in resistance mode (or one trainer level, if that is coarser) |
| `space` | pause or resume the clock |
| `m` | power match off (ERG holds the trainer's watts) or back on; it keeps learning while off |
| `d` | the device picker (see [Choosing devices](#choosing-devices)) |
| `f` | full screen |
| Esc | close a dialog, or else leave full screen |
| `q` | disconnect and quit; asks first once you have started, until the ride's planned steps are done |

Each has a button too, except for `d` (press the devices), Esc and `q` (close the window). The arrows show
only while they have something to change. The ride's keys do nothing while a dialog is open.

## Workouts

`--workout FILE` (with or without `--demo`) rides a planned workout written in a subset of
[intervals.icu](https://intervals.icu)'s workout text. Its name is the file's name. For example, `threshold.txt`:

```text
Warmup
- 10m ramp 50-75%

Main set 4x
- 4m 105%
- 3m 55%

Cooldown
- 5m 50%
```

- A line on its own (`Warmup`) is a section header: it labels the steps under it.
- A header ending in `4x` (`Main set 4x`, or just `4x`) repeats its steps, up to the next blank line, that many times.
- A step is `- [label] <duration> <target>`. Durations: `30s`, `5m`, `1h`, `1m30s`. Targets: `75%` (of your FTP),
  `250w`, `ramp 50-75%`, `ramp 150-250w`, or `freeride` for no target.
- Anything else (zones, ranges, distances, cadence, heart-rate or pace targets, repeats inside repeats) is refused,
  naming the line. Targets in % need your FTP in the [config file](#config-file).

If the file cannot be ridden, the app stops at start and says why, before connecting to anything.

The workout starts in ERG: the first step's target goes to the trainer as soon as it connects. Each target goes
through power match like any other, and ramps move the target about once a second. A trainer that takes no power targets
rides the whole workout in resistance mode, with a notice saying so.

A `freeride` step puts the trainer in resistance mode at your last resistance (0% if you set none) and you in manual
control, with the keys of [the default ride](#the-default-ride). Your own watts or resistance hold through any
`freeride` steps that follow, until the next step with a target, which is ridden as you rode the workout before: in
ERG, or in resistance mode if you had pressed `r` during a step with a target. A trainer without resistance control keeps
the watts of the step before, for you to change.

| Key, in a step with a target | |
|---|---|
| left / right | intensity +-1% (50-150%, 100% at every start), which scales every target: also in resistance mode |
| up / down | in resistance mode: resistance, as in a step without a target |
| `r` | resistance mode: type the percentage; the workout keeps running and shows its target as guidance |
| `e` | back to ERG at the workout's target (nothing to type) |
| `space`, `m`, `d`, `f`, `q` | as in a step without a target |

There is no key to skip a step: it is too easy to press by mistake.

On the left are the current step, the time left in it (in the warning colour in its last 10 s when it or the next
step has a target, so that the change does not catch you out), and the next step.

When the workout runs out, the app adds a 5-minute **Extension**, and another each time one runs out. It is
ridden like a `freeride` step, and your own watts or resistance hold across later Extensions. The ride is not recorded.

## Develop

```sh
uv run pytest && uv run mypy src tests && uv run ruff check src tests
```

`devices/` is everything that talks to a device. `ftms.py`, `hrs.py` and `cps.py` are the protocols (pure, tested),
`bluetooth.py` finds and connects to any Bluetooth LE device, and `advertisement.py` is what it sees in a scan. `trainer.py` sends a connected trainer its targets,
`trainer_session.py` keeps it at the ride's wanted target across connections (tested), `sensors.py` turns a connected
sensor's data into samples and reads its battery (tested), and `link.py` keeps each device connected. `devices.py`
describes each device once (its name, Bluetooth service, demo stand-in and, for sensors, how to start it), `rig.py` has
the devices in use (tested), `remembered.py` finds, reads and writes the remembered ones (tested), and `simulator.py`
holds the pretend ones behind `--demo`.

`riding/` is what the trainer should be doing, all of it pure and tested. `modes.py` is what the rider can ask of the
trainer, `capabilities.py` what the trainer can do, and `readings.py` picks which source each metric shows.
`power_match.py` works out the corrected ERG target from the trainer's and the power meter's power. `ride_clock.py` is
the workout clock, `power_history.py` the 3 s mean of the power and its history, and `scaled_workout.py` the workout
at the rider's intensity: its targets and steps. `ride_control.py` has what the rider chose and brings these together
into what the trainer is sent and the facts a front end shows, from the rider's keys, samples and time.

`workouts/` is pure and tested too: `workout.py` is the workout model and where the rider is in it at any time,
`intervals_text.py` reads intervals.icu's workout text into it, and `power_zone.py` puts watts in a power zone.

The window is in `gui/`. `screen.py` puts the facts in words, colour roles and buttons, `strip.py` works out the strip,
`dialogs.py` what the dialogs hold, and `picker.py` the device picker's rows from a scan (all four pure, tested).
`drawing.py` places it all in the window with `canvas.py`'s text and shapes, and `window.py` is the
[pygame-ce](https://pyga.me/) window: the frames, the keys and the clicks (tested with real events in a hidden window).

Beside the folders, `cli.py` starts the app, `config.py` finds and reads the config file (pure, tested), and `ride.py`
runs a ride: the devices, and `ride_control.py` once a second (tested).

The FTMS spec types the resistance parameter as UINT8 in one place and SINT16 in another; the trainer
sends SINT16 and falls back to UINT8 if the trainer answers "invalid parameter".
