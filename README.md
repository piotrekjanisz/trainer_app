# trainer_app

Ride any Bluetooth FTMS smart trainer from the terminal in two modes:

- **ERG**: the trainer holds a target power whatever your cadence or gear.
- **Resistance**: a fixed brake level, given as 0-100% of the range the trainer reports.

## Run

With [uv](https://docs.astral.sh/uv/) installed:

```sh
uv run trainer_app                     # connects to the first FTMS trainer it finds
uv run trainer_app --name SUITO        # or the one with this in its name
uv run trainer_app --address <MAC>     # or connect directly
uv run trainer_app --demo              # simulated trainer, no Bluetooth needed
uv run trainer_app --hr                # also use the first heart-rate strap found
uv run trainer_app --hr Polar          # or the one with this in its name
uv run trainer_app --hr-address <MAC>  # or connect to it directly
uv run trainer_app --demo --hr         # simulated trainer and strap
uv run trainer_app --power             # also use the first power meter found
uv run trainer_app --power Assioma     # or the one with this in its name
uv run trainer_app --power-address <MAC>  # or connect to it directly
uv run trainer_app --demo --hr --power # simulated trainer, strap and power meter
```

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
corrected target. Each ride starts learning afresh. In the demo, the trainer drifts from 2% to 6% above the power meter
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
| `q` | disconnect and quit |

The Devices pane shows each device and where its connection stands, with the strap's battery level when it reports
one. If the trainer drops, the app reconnects and restores your target.

## Develop

```sh
uv run pytest && uv run mypy src tests && uv run ruff check src tests
```

`ftms.py` and `hrs.py` are the protocols (pure, tested), `bluetooth.py` finds and connects to any Bluetooth LE device,
`trainer.py` and `strap.py` use a connected trainer or strap, `link.py` keeps each device connected, `devices.py`
describes each device once (its name, Bluetooth service, demo stand-in and, for sensors, how to read it),
`config.py` finds and reads the config file (pure, tested), `readings.py` picks which source each metric shows, `power_match.py` works out the corrected ERG target from the
trainer's and the power meter's power (pure, tested), `workout.py` is the workout model and where the rider is in it at
any time, `intervals_text.py` reads intervals.icu's workout text into it (both pure, tested), `tui.py` is the [Textual](https://textual.textualize.io/) app,
and `simulator.py` holds the pretend devices behind `--demo`.
The FTMS spec types the resistance parameter as UINT8 in one place and SINT16 in another; the trainer
sends SINT16 and falls back to UINT8 if the trainer answers "invalid parameter".
