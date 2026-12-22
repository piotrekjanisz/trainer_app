# Glossary

**Trainer**: the FTMS smart trainer. The only device that takes targets (ERG power or resistance), and the one the
app needs to ride.

**Sensor**: a device the app only reads from: a heart-rate strap or a power meter. A sensor is optional, connects and
reconnects on its own, and never stops the trainer from working. _Avoid_: accessory, peripheral (the trainer is a
peripheral too).

**Heart-rate strap**: a sensor offering the Bluetooth Heart Rate Service (0x180D). Also covers watches and armbands that
broadcast HR.

**Power meter**: a sensor offering the Bluetooth Cycling Power Service (0x1818): pedals, cranks or a spider. Measures
power at the bike, unlike the trainer's own estimate. The app reads power and cadence from it.

**Fallback**: the reading a metric shows when its preferred source is missing or stale: the trainer's HR when no strap
is sending, the trainer's power and cadence when no power meter is sending. A source is stale after 3 s without data.

**Source**: where a reading comes from: the trainer, the heart-rate strap or the power meter. Each metric has a
preferred source and a fallback.

**Sample**: one set of readings from a source (power, cadence, speed, heart rate), each possibly missing. Every
source's data is turned into a sample, so the rules for choosing a source don't depend on the protocol.

**Status**: where a device's connection stands: looking for it, connected, or retrying after a failure. The Devices
pane shows one per device. _Avoid_: state (too general).

**Power match**: (not built yet) ERG in which the app keeps adjusting the trainer's target so that the *power meter*,
rather than the trainer, reads the wanted watts. The trainer is sent the wanted watts divided by the correction ratio.
On by default whenever a power meter is sending. See ADR 0002.

**Correction ratio**: power meter watts ÷ trainer watts, over the last 3 minutes of usable riding. It starts each ride
at 1.0 and is relearned throughout, because the gap between the two drifts as the trainer warms up. Shown as MATCH,
as a percentage. _Avoid_: offset (an offset is in watts; the ratio is a factor).

**Remembered devices**: (not built yet) the sensors and trainer the app connected to before, used again without flags.
