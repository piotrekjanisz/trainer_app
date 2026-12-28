# trainer_app

Ride any Bluetooth FTMS smart trainer from the terminal in two modes:

- **ERG**: the trainer holds a target power whatever your cadence or gear.
- **Resistance**: a fixed brake level, given as 0-100% of the range the trainer reports.

## Run

With [uv](https://docs.astral.sh/uv/) installed:

```sh
uv run trainer_app                          # connects to your devices, or lets you choose them the first time
uv run trainer_app --demo                   # simulated trainer, strap and power meter, no Bluetooth needed
uv run trainer_app --workout threshold.txt  # ride a workout (see Workouts below)
```

### Choosing devices

The first time, the app opens the **device picker**: one section each for the trainer, a heart-rate strap and a power
meter, filled live with the devices nearby that advertise that kind (name and signal strength). A device advertising
two kinds, such as a trainer that also broadcasts heart rate, is listed in both. Up and down move, Enter picks the
highlighted device for its kind (the picker stays open for the other kinds), and Esc closes it. Sensors are optional:
their **None** row means none of that kind. Only the trainer is needed to ride; with Esc and no trainer picked, the
Devices pane reads `not chosen, press d`.

The app remembers what you pick, by Bluetooth address, and connects to it at every start without asking. A remembered
device that is not around is retried until it shows up, with its status in the Devices pane; the app never takes
another device of the same kind instead. Press `d` at any time, mid-ride included, to change devices: the ride carries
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

A power meter works the same way for power and cadence: POWER shows its watts, with the trainer's own beside it as
TRAINER W, and CADENCE comes from its crank data (or the trainer's, if it sends none).

With a power meter sending, ERG holds your watts as the power meter reads them (power match). The app learns how far
the two read apart (power meter W ÷ trainer W over the last 3 minutes of steady riding at 40 rpm or more) and sends the
trainer the wanted watts corrected by that ratio. For the first minute of a ride ERG holds the trainer's watts, then
the correction is applied; after that it follows drift as the trainer warms up, by at most 1% every 30 s. The Target
line reads `ERG 250 W · matched` while it is at work. MATCH, next to TRAINER W, shows the correction (`+3.1%`, or `…`
while learning): in warning colour from 10% apart, and in error colour with `!` beyond 15%, when the app stops
following the power meter until it reads within 15% again. If the power meter drops out, the trainer keeps its last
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

| Key | |
|---|---|
| `e` | ERG: type the watts, Enter |
| `r` | resistance: type the percentage of the trainer's range, Enter |
| up / down, `+` / `-` | +-5 W in ERG, +-1% in resistance mode (or one trainer level, if that is coarser) |
| `m` | power match off (ERG holds the trainer's watts) or back on; it keeps learning while off |
| `d` | the device picker (see [Choosing devices](#choosing-devices)); the ride's keys do nothing while it is open |
| `q` | disconnect and quit |

The Devices pane shows each device and where its connection stands, with the strap's battery level when it reports
one. If the trainer drops, the app reconnects and restores your target.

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
through power match like any other, and ramps move the target about once a second. A `freeride` step puts the
trainer in resistance mode at your last resistance (0% if you set none), and goes back to ERG after it. A trainer
that takes no power targets rides the whole workout in resistance mode, with a notice saying so.

The **workout clock** starts on your first pedal stroke. It pauses by itself 3 s after your cadence drops under
20 rpm, and runs again when you pedal. `space` pauses it until you press `space` again (pedalling does not resume
it), and also resumes a clock that paused by itself. The trainer keeps its target while the clock is paused.

| Key, during a workout | |
|---|---|
| up / down | ERG: intensity +-1% (50-150%, 100% at every start), which scales every target. In resistance mode or a `freeride` step: resistance, as without a workout |
| `r` | resistance mode: type the percentage; the workout keeps running and shows its target as guidance |
| `e` | back to ERG at the workout's target (nothing to type) |
| `space` | pause or resume the workout clock |
| `m`, `d`, `q` | as without a workout |

There is no key to skip a step: it is too easy to press by mistake.

Under the metrics, two large clocks: INTERVAL LEFT counts down the current step, and takes the warning colour in its last 10 s so
the next step does not catch you out; ELAPSED counts the workout clock up, with the workout's total in its label. The
Target line becomes the workout line, for example `Main set 2/4 · 262 W (105%) · next 3:00 at 138 W` (the % FTP is
shown when your FTP is set), with ` · resistance 40%` added in resistance mode. Under it: `paused` while the clock is
paused, and the intensity when it is not 100%. TARGET W, next to POWER, is the current target, in green while you are
in target: the last 3 s of the power shown average within 5% of it.

The chart at the bottom shows the whole workout on the workout clock: its targets as grey blocks (at the intensity, with
a gap for a `freeride` step), the power you rode as a line (each second the 3 s average of the power shown), and a red
line where you are. Without a workout, and once it is over, it shows the power over the last 10 minutes.

At the end the trainer keeps the last target, the line reads `Workout done`, and you are back in manual control:
up and down are +-5 W in ERG again. The ride is not recorded.

## Develop

```sh
uv run pytest && uv run mypy src tests && uv run ruff check src tests
```

`ftms.py` and `hrs.py` are the protocols (pure, tested), `bluetooth.py` finds and connects to any Bluetooth LE device,
`trainer.py` sends a connected trainer its targets, `trainer_session.py` keeps it at the ride's wanted target across
connections (tested), `sensors.py` turns a connected sensor's data into samples and reads its battery (tested),
`link.py` keeps each device connected, `devices.py`
describes each device once (its name, Bluetooth service, demo stand-in and, for sensors, how to start it),
`config.py` finds and reads the config file (pure, tested), `remembered.py` finds, reads and writes the remembered
devices (tested), `picker.py` works out the device picker's rows from a scan (pure, tested), `readings.py` picks which source each metric shows, `power_match.py` works out the corrected ERG target from the
trainer's and the power meter's power (pure, tested), `workout.py` is the workout model and where the rider is in it at
any time, `intervals_text.py` reads intervals.icu's workout text into it, `workout_ride.py` rides one: the workout clock,
intensity and what the trainer should be doing (all three pure, tested), `ride_control.py` brings these together into
what the trainer is sent and what the screen shows, from the rider's keys, samples and time (pure, tested), `tui.py` is
the [Textual](https://textual.textualize.io/) app, which shows `ride_control.py`'s view and carries its writes to the trainer,
and `simulator.py` holds the pretend devices behind `--demo`.
The FTMS spec types the resistance parameter as UINT8 in one place and SINT16 in another; the trainer
sends SINT16 and falls back to UINT8 if the trainer answers "invalid parameter".
