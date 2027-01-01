# 1. Sensors over Bluetooth LE only, power meter for display until power match

Date: 2026-12-21

## Status

Accepted. The "display only" point is superseded by ADR 0002 (power match), and the "CLI flags" point by ADR 0004
(remembered devices).

## Context

Riders want to see heart rate from a strap and power from a power meter, not only what the trainer reports. Most
straps and power meters speak both Bluetooth LE and ANT+. A power meter could also drive ERG (power match), which
needs a control loop, smoothing and limits on how far the trainer's target may drift.

## Decision

- Sensors connect over **Bluetooth LE only**, through bleak, which the app already uses for the trainer: the Heart Rate
  Service (0x180D) and the Cycling Power Service (0x1818). No ANT+: it would need a USB dongle and a second stack.
- The power meter is **display only**. It becomes the main power reading and supplies cadence, while ERG keeps
  targeting the trainer's own power. Power match is a later feature, and the code keeps a seam for it.
- Each device has its **own connect-and-retry loop**. A sensor dropping never interrupts the trainer, and a metric
  falls back to the trainer's reading when its sensor goes quiet.
- The screen shows a **battery level for sensors only**, read from the Battery Service when they offer it.
  Sensors run on coin cells that die mid-ride; trainers are mains-powered. (The trainer's row showed its
  capabilities instead, until the graphical screen of ADR 0005 left them out.)
- Sensors are chosen with opt-in CLI flags (`--hr`, `--power`, plus `-address` variants). Remembering devices
  between runs is a later feature.

## Consequences

- Riders with ANT+-only sensors are not served.
- ERG holds the trainer's watts, so the power meter may read a few percent differently until power match exists.
