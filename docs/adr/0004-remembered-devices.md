# 4. Remembered devices: picked in the app, kept in an app-written state file, found by address only

Date: 2026-12-27

## Status

Accepted. Supersedes the "sensors are chosen with CLI flags" point of ADR 0001.

## Context

Until now the trainer and sensors were chosen on every run with flags (`--name`, `--address`, `--hr`, `--power` and
their `-address` variants), and without a name or address the app took the first device advertising the right
service. Riders use the same trainer and sensors almost every time, so typing flags is a chore, and "the first one
found" can pick a neighbour's trainer or a training partner's strap.

## Decision

- **Devices are picked in the app**, in a device picker opened with `d` (and by itself when no trainer is
  remembered), and remembered as soon as they are picked. The device flags are removed outright.
- **They are kept in a separate file the app writes**, `devices.json` in `$XDG_STATE_HOME/trainer_app/`
  (`~/.local/state/trainer_app/`), or `%LOCALAPPDATA%\trainer_app\` on Windows. The config file stays the rider's own,
  written by hand: the app never writes `config.ini`, so it never rewrites the rider's comments or layout, and a
  broken state file costs nothing more than picking the devices again (the app acts as if nothing is remembered).
- **A device is identified by its Bluetooth address**, with its name kept only to show. Names are not unique (two
  riders' straps may share one) and some devices advertise none. On macOS the address is CoreBluetooth's per-machine
  UUID, which is stable on that machine, which is all a state file on that machine needs.
- **No fallback to "any device of that kind"** once one is remembered. A remembered device that is not around is
  retried, as any dropped device is, with its status in the Devices pane. Silently connecting to another trainer
  nearby would give control of someone else's trainer, and the picker does not open by itself for a missing device
  either: the rider may just not have woken it yet.
- **`--demo` never reads or writes the file**, and has no picker: it always uses the simulated trainer, strap and
  power meter.

## Consequences

- A first run needs the picker once; after that the app connects straight away.
- Moving to a new machine (or, on macOS, to another Mac) means picking the devices again.
- Replacing a device means picking the new one; a sensor is forgotten by picking None. The trainer can only be
  replaced, since the app needs one to ride.
- Changing the trainer or the power meter starts power match afresh, at a correction ratio of 1.0: the ratio
  belongs to one trainer and power meter pair (ADR 0002).
