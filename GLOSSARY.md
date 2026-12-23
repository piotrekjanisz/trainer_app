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

**Power match**: ERG in which the app keeps adjusting the trainer's target so that the *power meter*,
rather than the trainer, reads the wanted watts. The trainer is sent the wanted watts divided by the correction ratio.
On by default whenever a power meter is sending. See ADR 0002.

**Correction ratio**: power meter watts ÷ trainer watts, over the last 3 minutes of usable riding. It starts each ride
at 1.0 and is relearned throughout, because the gap between the two drifts as the trainer warms up. Shown as MATCH,
as a percentage. _Avoid_: offset (an offset is in watts; the ratio is a factor).

**Remembered devices**: (not built yet) the sensors and trainer the app connected to before, used again without flags.

**Workout**: (not built yet) a planned ride: a sequence of steps, each with a duration and a target (or none). Loaded
from a file with `--workout`; its name is the file's name. The app's workout model is independent of any file format;
each format has its own parser into it. See ADR 0003.

**Step**: (not built yet) one part of a workout, with a duration in time and a target: steady (one target), a ramp,
or free ride. Steps may carry a label, from the line or the section they are in.

**Ramp**: (not built yet) a step whose target moves evenly from a start to an end target over its duration.

**Repeat**: (not built yet) a block of steps ridden a number of times in a row (`4x`). One level only: a repeat holds
no other repeat.

**Free ride**: riding with no target: the app's mode before the rider picks one, and a workout step without a target.
A free-ride step in an ERG workout puts the trainer in resistance mode at the rider's last resistance.

**FTP**: (not built yet) functional threshold power, in watts, set in the config file. A target given as % FTP is
turned into watts with it when the workout is loaded.

**Intensity**: (not built yet) a percentage, 100% at the start of every run and 50-150%, that scales every remaining
workout target. The up and down keys change it by 1% while an ERG workout is running. _Avoid_: bias, offset.

**In target**: (not built yet) the 3 s average of the power shown is within ±5% of the current workout target. TARGET W
is shown in green then.

**Workout clock**: (not built yet) the time ridden into the workout. It starts on the first pedal stroke, pauses by
itself when cadence stays under 20 rpm for 3 s and on `space`, and resumes when the rider pedals again or presses
`space`. The trainer keeps its target while it is paused.

**Config file**: (not built yet) the rider's own settings, written by hand: `config.ini` in
`$XDG_CONFIG_HOME/trainer_app/` (`~/.config/trainer_app/` by default), or `%APPDATA%\trainer_app\` on Windows.
