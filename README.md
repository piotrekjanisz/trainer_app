# suito-trainer

Ride an Elite Suito (or any Bluetooth FTMS smart trainer) from the console in two modes:

- **ERG**: the trainer holds a target power whatever your cadence or gear.
- **Resistance**: a fixed brake level, given as 0-100% of the range the trainer reports.

## Run

WSL2 has no Bluetooth, so run it with Windows Python. From PowerShell, with [uv](https://docs.astral.sh/uv/)
installed (`winget install astral-sh.uv`):

```powershell
uv tool install \\wsl.localhost\Ubuntu-20.04\home\piotrekjanisz\work\suito-trainer
suito                     # scans for a trainer named like "SUITO"
suito --address <MAC>     # or connect directly
```

Close Zwift, MyETraining and other apps first: an FTMS trainer gives control to one app at a time.

```
erg 200      hold 200 W
res 40       brake at 40% of the trainer's range
+ / -        +-10 W in ERG, +-5% in resistance mode; "+ 25" for a custom step
quit
```

A status line with power, cadence, speed (and heart rate, if the trainer relays it) prints every 2 s.

## Develop

```sh
uv run pytest && uv run mypy src tests && uv run ruff check src tests
```

`ftms.py` is the protocol (pure, tested), `trainer.py` the Bluetooth connection, `cli.py` the console.
The FTMS spec types the resistance parameter as UINT8 in one place and SINT16 in another; the trainer
sends SINT16 and falls back to UINT8 if the trainer answers "invalid parameter".
