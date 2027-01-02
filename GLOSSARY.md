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

**Sample**: one set of readings from a source (power, cadence, heart rate), each possibly missing. Every
source's data is turned into a sample, so the rules for choosing a source don't depend on the protocol.

**Status**: where a device's connection stands: looking for it, connected, or retrying after a failure. The top of the
screen shows one per device. _Avoid_: state (too general).

**Power match**: ERG in which the app keeps adjusting the trainer's target so that the *power meter*,
rather than the trainer, reads the wanted watts. The trainer is sent the wanted watts divided by the correction ratio.
On by default whenever a power meter is sending. See ADR 0002.

**Correction ratio**: power meter watts ÷ trainer watts, over the last 3 minutes of usable riding. It starts each ride
at 1.0 and is relearned throughout, because the gap between the two drifts as the trainer warms up. Shown as Match,
as a percentage. _Avoid_: offset (an offset is in watts; the ratio is a factor).

**Remembered devices**: the trainer and sensors last picked in the device picker, connected to again at every start
by their Bluetooth address, never to another device of the same kind. Kept in `devices.json`, a file the app writes in
`$XDG_STATE_HOME/trainer_app/` (`~/.local/state/trainer_app/` by default), or `%LOCALAPPDATA%\trainer_app\` on
Windows; never in the config file. See ADR 0004.

**Device picker**: the dialog where the rider chooses the trainer and at most one sensor of each kind, from what a scan
finds nearby. Opens with `d`, and by itself when no trainer is remembered. The ride carries on behind it.

**Rig**: the trainer and sensors in use for this ride, each with its status. Picks in the device picker change it one
at a time, in the order they were made.

**Workout**: a planned ride: a sequence of steps, each with a duration and a target (or none). Loaded
from a file with `--workout`; its name is the file's name. The app's workout model is independent of any file format;
each format has its own parser into it. See ADR 0003.

**Step**: one part of a workout, with a duration in time and a target: steady (one target), a ramp,
or free ride. Steps may carry a label, from the line or the section they are in.

**Ramp**: a step whose target moves evenly from a start to an end target over its duration.

**Repeat**: a block of steps ridden a number of times in a row (`4x`). One level only: a repeat holds
no other repeat.

**Free ride**: riding with no target: the app's mode before the rider picks one, and a workout step without a target.
A free-ride step in an ERG workout puts the trainer in resistance mode at the rider's last resistance.

**Last resistance**: the resistance the rider last set, as the trainer took it on: clamped to its range, and not one it
refused; 0% until one is set. Free-ride steps and Extensions are ridden at it.

**FTP**: functional threshold power, in watts, set in the config file. A target given as % FTP is
turned into watts with it when the workout is loaded.

**Power zone**: one of seven bands of power, Z1 to Z7, by whole % of FTP: up to 55% is Z1, 75% Z2, 90% Z3, 105% Z4,
120% Z5, 150% Z6, and anything above is Z7. A workout step's zone comes from its watts at the current intensity, a
ramp's from its middle. A free-ride step has none, and neither has any step without an FTP. _Avoid_: level.

**Intensity**: a percentage, 100% at the start of every run and 50-150%, that scales every remaining
workout target. The left and right keys change it by 1% while a workout is running, in resistance mode too. An
Extension has none. _Avoid_: bias, offset.

**In target**: the 3 s average of the power shown is within ±5% of the target: the workout's, in resistance mode too,
or the rider's own in ERG. The gauge is green then, and says `On target`.

**Workout clock**: the time ridden, with or without a workout; in a workout, also how far into it the rider is. It
starts on the first pedal stroke, stops by itself when cadence stays under 20 rpm for 3 s, and goes on when the rider
pedals again. `space` pauses it, until `space` is pressed again or the rider stops pedalling and starts again,
and resumes it after a stop of its own. The trainer
keeps its target while it is stopped.

**Extension**: a 5-minute step without a target that the app adds when the workout runs out, and again each time one
runs out. Ridden at the rider's last resistance, with the rider in manual control: a target of their own holds across
later Extensions. There are none without a workout. _Avoid_: cooldown (a planned step), free ride (the wider term,
which the screen does use for what comes after the last step).

**Strip**: the picture of the whole ride along the bottom of the screen: the workout's steps, the power ridden, and a
line at now. It grows by 5 minutes each time the clock reaches its end.

**Config file**: the rider's own settings, written by hand: `config.ini` in
`$XDG_CONFIG_HOME/trainer_app/` (`~/.config/trainer_app/` by default), or `%APPDATA%\trainer_app\` on Windows.
