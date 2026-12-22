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
TRAINER W, and CADENCE comes from its crank data (or the trainer's, if it sends none). ERG still holds the trainer's
watts, so the two may differ by a few percent.

`uv tool install .` makes `trainer_app` available everywhere. WSL2 has no Bluetooth: there, install it with Windows
Python instead, running `uv tool install <\\wsl.localhost path to this directory>` from PowerShell.

Close Zwift, MyETraining and other apps first: an FTMS trainer gives control to one app at a time.

| Key | |
|---|---|
| `e` | ERG: type the watts, Enter |
| `r` | resistance: type the percentage of the trainer's range, Enter |
| up / down, `+` / `-` | +-5 W in ERG, +-1% in resistance mode (or one trainer level, if that is coarser) |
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
`readings.py` picks which source each metric shows, `tui.py` is the [Textual](https://textual.textualize.io/) app,
and `simulator.py` holds the pretend devices behind `--demo`.
The FTMS spec types the resistance parameter as UINT8 in one place and SINT16 in another; the trainer
sends SINT16 and falls back to UINT8 if the trainer answers "invalid parameter".
