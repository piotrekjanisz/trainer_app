# 3. Structured workouts: one model, a parser per format, power targets only

Date: 2026-12-23

## Status

Accepted.

## Context

Riders follow planned workouts: a warm-up, repeated intervals, recoveries. These are written in several established
formats (Zwift's XML, TrainerRoad's .erg/.mrc, intervals.icu's text, FIT workouts), with targets in watts or as a
percentage of FTP. The app should ride them in ERG, and also in resistance mode, which some riders prefer for intervals.
None of these formats describes resistance.

## Decision

- **One workout model, independent of format.** Steps (steady, ramp, free ride) with a duration in time, and repeats of
  a block, one level deep. A target is either watts or % FTP. Each format gets its own parser into this model; the
  rest of the app only knows the model. Distance-based steps and cadence, heart-rate or pace targets are left out
  until a format we parse needs them; a parser refuses a file that uses them, naming the line, rather than riding
  something else.
- **First format: a subset of intervals.icu's workout text**, because it is easy to write by hand: section headers,
  `Nx` repeat blocks, and steps such as `- 5m 75%`, `- 30s 300w`, `- 10m ramp 50-75%` and `- 5m freeride`. Zones,
  ranges, cadence and nested repeats are refused. Zwift's XML is not a goal for now; .erg/.mrc would be the next one.
- **FTP lives in the rider's config file** (`config.ini`, `[rider] ftp`), read with the standard library, so that a
  later feature (remembered devices) can share it. There is no `--ftp` flag. A % FTP workout without an FTP is refused
  at start.
- **Power targets everywhere; resistance mode is guidance only.** In ERG the app sends each target (through power match
  when a power meter is sending). In resistance mode the rider sets the resistance, and the app shows the target next
  to the power being ridden, green when in target (3 s average within ±5%). Working out a resistance from a power
  target would need a model of each trainer and of the rider's cadence, which the app does not have.
- **Every ride is a workout** (added on 2027-01-02). Without `--workout` the app rides one free-ride step of 30 minutes
  that it builds itself, and then Extensions. Riding with and without a workout were two modes of operation that every
  part of the app had to tell apart. The length is fixed: neither a flag nor a setting.
- **Steps without a target are ridden in manual control** (changed on 2027-01-02): free-ride steps, the default ride and
  Extensions alike. After a step with a target they start in resistance mode at the rider's last resistance, as a trainer
  cannot be left without a target; the rider can change that, or type watts of their own. What they choose carries on
  through further steps without a target and ends with the next step that has one, which is ridden as the workout was
  before: in ERG, or in resistance mode if the rider chose that during a step with a target. Before, `e` did nothing in a
  free-ride step and a resistance typed there kept the rider in resistance mode afterwards, so there were two kinds of
  free ride, and a default ride made of such a step would have had no ERG. Manual control in the default ride
  only was rejected for the same reason.
- **A trainer without resistance control is not sent a resistance the rider did not ask for** (added on 2027-01-02): in a
  step without a target it keeps the watts it holds, or has no target until the rider types watts.
- **What the trainer does not take on does not come back later** (added on 2027-01-01). In steps with a target:
  - A clamped resistance: the value the trainer took on becomes the rider's last resistance, also for later free-ride
    steps and Extensions, unless the rider has set a newer one meanwhile.
  - A refused resistance is forgotten, and the ride goes back to what it was doing: following the workout in ERG, or
    resistance mode at the resistance last taken on. With a trainer that has not taken anything on yet, it follows the
    workout in ERG, or stays in resistance mode if that trainer has no ERG.
  - A refused `e` goes back to resistance mode at the last resistance, until the rider presses `e` again. A new step's
    target refused while already following in ERG is different: the ride stays in ERG and tries the next step's.

  In steps without a target (added on 2027-01-02), a refused target goes back to the last one the trainer took on. It goes
  back to the last resistance instead if the trainer has taken on none, or if the rider has chosen nothing since the last
  step with a target: that step's target is over. A refusal never changes how the steps with a target are ridden, except
  that an `r` from such a step, sent only once the next one had begun, is taken back as above.
- **The workout clock follows the rider**: it starts on the first pedal stroke and pauses by itself when the rider
  stops pedalling, as well as on `space`. The trainer keeps its target while paused, so nothing changes under the
  rider when they stop briefly.
- **The rider stays in control without editing the workout**: left and right change the intensity (1% steps, 50-150%),
  up and down the resistance in resistance mode, `r` and `e` switch between resistance and ERG
  while the workout keeps running. The intensity changes only during steps with a target (changed on 2027-01-02): in the
  others, left and right change the rider's own watts. There is no key to skip a step: it is too easy to press by mistake mid-interval.
- **After the workout come Extensions** (changed on 2026-12-29, with the graphical screen): 5-minute steps without a
  target, one after another, ridden like any free-ride step. Before, the trainer held the
  workout's last target, which after a hard last step kept the rider at it.
- **Loaded with `--workout FILE`**, or else the default ride. No library, no picker, no editor, no recording of the ride.

## Consequences

- A second format means a new parser and its tests, not changes to the workout model or to riding a workout.
- Workouts written for resistance (if any format has them) cannot be ridden as written.
- Without an FTP in the config file, only workouts in watts can be ridden.
- ERG ramps send a new target about once a second, so power match learns little during a ramp, as its targets keep
  changing.
- Rides are not saved: riders who want a record still need another app or their head unit.
