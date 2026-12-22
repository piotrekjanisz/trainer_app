# 2. Power match: ERG corrected by a correction ratio learned during the ride

Date: 2026-12-22

## Status

Accepted. Supersedes the "power meter is display only" point of ADR 0001.

## Context

In ERG the trainer holds its own estimate of power, which can differ by a few percent from what a power meter
measures at the bike. On some trainers that gap is not fixed: it drifts as the trainer warms up during the first part
of a ride. Riders train to their power meter's numbers, so ERG should hold the wanted watts as the power meter reads
them.

A feedback loop that sends the trainer a new target every second would sit on top of the trainer's own ERG loop. Two
loops tend to fight each other, and the 1-2 s noise in power at the pedals would make the trainer hunt.

## Decision

- **A correction ratio, not a second fast loop.** The trainer is sent `wanted ÷ ratio`, where the ratio is power meter
  watts ÷ trainer watts. The trainer's ERG loop still does the fast work; the app only moves its target now and then.
  A ratio, unlike an offset in watts, stays valid when the wanted watts change.
- **Learned during the ride.** Each ride starts at 1.0 (plain ERG). The first ratio is applied after 60 s of usable
  riding. After that, the ratio is the sum of power meter watts ÷ the sum of trainer watts over a rolling 3-minute
  window, so it follows the drift. Totals are compared rather than sample against sample, because the two devices send
  at different rates and with different lag.
- **Small, rare steps.** A new trainer target goes out at most every 30 s, only when it differs from the current one
  by at least 2 W, and moves at most 1% per update.
- **Usable samples only**: ERG mode, both trainer and power meter fresh, cadence at least 40 rpm (low enough for
  low-cadence workouts), and at least 10 s since the trainer's target last changed, as the trainer is still settling
  until then.
- **Kept, not reset**: the ratio and its window carry over when the wanted watts change and when the trainer
  reconnects. Nothing is saved between rides, because the drift follows how long the trainer has been running.
- **Power meter drops out**: the last corrected target is kept and the ratio is frozen until the power meter is back.
  The rider gets no sudden step in the middle of an interval.
- **Limits**: drift of 10% or more is shown as a warning on the MATCH reading. Beyond ±15% the app stops trusting the
  power meter: the ratio freezes at its last value inside the limit, MATCH shows an error, and matching picks up again
  by itself once the window's ratio is back inside ±15%. Without a hard limit, a failing power meter sending 0 W or
  half power would drive the trainer toward its maximum.
- **On by default** whenever a power meter is sending; `m` switches it off and on for the ride. Learning carries on
  while it is off, so switching it back on applies an up-to-date ratio. The Target line shows `· matched` while it is
  active. A MATCH metric next to TRAINER W shows the correction as a percentage (`+3.1%`), `…` while learning,
  and is hidden when power match is off.
- The logic is a pure module, `power_match.py` (samples and time in, trainer target out), kept apart from the
  Bluetooth and the TUI so it can be tested on its own. The demo trainer's bias drifts over the first 15 minutes, so
  `--demo --power` shows matching at work.

## Consequences

- ERG with a power meter holds the power meter's watts, to within the 2 W step, after the first minute of riding.
- For the first 60 s of each ride ERG holds the trainer's watts, and a step of a few watts follows when the first
  ratio is applied.
- A power meter that is off by more than 15% stops being followed, with an error shown rather than a wrong workout.
- Saving the learned ratio between rides is left for a later issue.
