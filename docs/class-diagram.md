# Class diagram

- **UI** (`gui/`): the window, which draws the ride's view and passes on the rider's keys and clicks (`window.py`,
  `drawing.py`, `canvas.py`), and, pure, what the screen says, the strip, the dialogs and the device picker's rows
  (`screen.py`, `strip.py`, `dialogs.py`, `picker.py`)
- **RideWiring**: the one place that wires the rig, the trainer session and the ride control together, with the 1 s tick;
  no UI (`ride.py`)
- **Core**, independent of screen and Bluetooth:
  - `riding/`: what the rider can ask for, which source each metric shows, power match, riding a workout, and riding as a
    whole: what the trainer is sent and the facts a front end shows (`modes.py`, `capabilities.py`, `readings.py`,
    `power_match.py`, `power_history.py`, `ride_clock.py`, `scaled_workout.py`, `ride_control.py`)
  - `workouts/`: the workout model, reading one, and power zones (`workout.py`, `intervals_text.py`, `power_zone.py`)
- **DeviceConnection** (`devices/`): what each device is, the rig (the devices in use, swapped one pick at a time), which
  ones are remembered, keeping each device connected, keeping the trainer at the ride's target, the sensors' samples, the
  FTMS, Heart Rate and Cycling Power protocols, and the links to real or simulated devices (`devices.py`, `rig.py`,
  `remembered.py`, `link.py`, `advertisement.py`, `bluetooth.py`, `trainer.py`, `trainer_session.py`, `sensors.py`,
  `ftms.py`, `hrs.py`, `cps.py`, `simulator.py`, and `BleakClient` from the bleak library)

The folders depend on each other one way only: `gui/` on all the others, `devices/` on `riding/`, and `riding/` on
`workouts/`.

Every ride has a workout: without a file, `DEFAULT_RIDE` in `workout.py`. `RideControl` alone owns what the rider chose:
following the workout in ERG or riding at a resistance, the last resistance, their own target in steps without one, and
the intensity, which it changes by swapping its `ScaledWorkout` for a new one. The trainer's answers
correct that choice. `ScaledWorkout` knows nothing of modes or resistance.

`Mode`, `Status` and `Command` are type unions in the code, drawn here as inheritance because Mermaid has no union
notation. `stay_connected`, `sensors.session` and the sensors' `start_*` are functions, drawn as classes. `devices.py` holds one `Device` for
the trainer (`TRAINER`) and one `Sensor` per sensor (`SENSORS`); `DEVICES` has them all, by `Source`.

```mermaid
classDiagram
    namespace UI {
        class RideWindow {
            +run()
            +dialog
            +pressable
            +full_screen
            +notices()
            +ride_changed()
            +devices_changed()
            +tell(notice)
        }
        class Drawing {
            +draw(surface, frame)
            +pressable
        }
        class Frame {
            +of(view, statuses, size, ...)$ Frame
        }
        class Canvas {
            +text()
            +number()
            +box()
            +dot()
        }
        class Screen {
            +name
            +devices
            +left
            +gauge
            +right
            +ridden
            +how_to_go_on
            +buttons
            +steppers
        }
        class strip {
            <<functions>>
            span_s, top_w, power_lines
        }
        class TargetEntry {
            +typing(text)
            +erased()
            +target()
        }
        class DevicePicker {
            +highlighted Pick
            +moved(rows)
            +showing(sections)
        }
        class QuitQuestion
        class Row {
            +KnownDevice device
            +str note
            +chosen
        }
        class Section {
            +Source source
            +label
        }
        class Pick {
            +Source source
            +KnownDevice device
        }
    }
    namespace RideWiring {
        class Ride {
            +run(listener)
            +view() View
            +nudge_power(up)
            +nudge_resistance(up)
            +erg() bool
            +target(mode)
            +toggle_pause()
            +toggle_power_match()
            +choose(source, device)
            +can_choose
            +chosen
            +statuses
            +rig_changed()
            +session(source) Session
        }
        class RideListener {
            <<protocol>>
            +ride_changed()
            +devices_changed()
            +tell(notice)
        }
    }
    namespace Core {
        class Capabilities
        class Rejected {
            +reason
        }
        class PowerRange {
            +clamp(watts)
        }
        class ResistanceRange {
            +step_percent
            +tenths_at(percent)
            +percent_of(tenths)
        }
        class RideControl {
            -Mode wanted
            -Mode confirmed
            -Mode sent
            -choice: in ERG or not, last resistance
            -manual: in a step without a target
            +record(source, sample, at)
            +tick(at)
            +target(mode, at)
            +erg(at) bool | Notice
            +nudge_power(up, at)
            +nudge_resistance(up, at)
            +toggle_pause(at)
            +toggle_power_match()
            +trainer_connected(capabilities, at) Notice | None
            +trainer_lost()
            +device_swapped(source)
            +next_write(at) Write | None
            +write_finished(write, applied) Notice | None
            +view(at) View
        }
        class Write {
            +id
            +Mode target
        }
        class View {
            +Mode wanted
            +shown
            +trainer_power_w
            +show_trainer_power
            +match
            +elapsed_s
            +stopped
            +pedalling_starts_it
            +target_w
            +mean_power_w
            +in_target
            +power_history
            +workout
            +power_adjustable
            +resistance_adjustable
        }
        class WorkoutView {
            +name
            +duration_s
            +steps
            +step_index
            +interval_left_s
            +ending_soon
            +intensity_percent
            +over
            +has_target
        }
        class StepView {
            +start_s
            +end_s
            +duration_s
            +label
            +repeat
            +ramp
            +from_w
            +to_w
            +zone
        }
        class Zone {
            <<enumeration>>
            Z1 to Z7
            +of(watts, ftp)$ Zone
        }
        class Notice {
            +text
            +severity
        }
        class Mode {
            <<union>>
        }
        class Free
        class Erg
        class Resistance
        class Readings {
            +record(source, sample, at)
            +shown(at) Sample
            +latest(source, at) Sample
        }
        class Source {
            <<enumeration>>
            TRAINER
            HEART_RATE_STRAP
            POWER_METER
        }
        class Sample
        class PowerMatch {
            +on
            +record(at, mode, trainer, power_meter)
            +target(wanted, at) int
            +wanted_for(trainer_w) int
            +reading() Learning | Correction | None
            +toggle()
        }
        class RideClock {
            +record(at, cadence_rpm)
            +toggle(at)
            +elapsed_s(at)
            +stopped(at)
            +pedalling_starts_it(at)
        }
        class PowerHistory {
            +points
            +record(source, watts, at)
            +mean_w(source, at)
            +reach(elapsed_s, mean_w)
        }
        class ScaledWorkout {
            <<immutable>>
            +workout
            +ftp
            +intensity_percent
            +nudged(up) ScaledWorkout
            +has_targets
            +over(elapsed_s) bool
            +target_w(elapsed_s) int | None
            +view(elapsed_s) WorkoutView
        }
        class Workout {
            +name
            +items
            +in_watts(ftp) Workout
            +ridden
            +at(seconds) Moment | None
            +duration_s
        }
        class RiddenStep {
            +step
            +start_s
            +end_s
            +repeat
            +ends_w
            +target_w(into_s) float | None
        }
        class Moment {
            +index
            +target_w
            +time_left_s
        }
        class Learning
        class Correction {
            +percent
            +level
        }
        class Level {
            <<enumeration>>
            OK
            WARNING
            ERROR
        }
    }
    namespace DeviceConnection {
        class Advertisement {
            +str address
            +str name
            +int rssi
        }
        class Rig {
            +remembered(path, connect)$ Rig
            +fixed(connectors)$ Rig
            +can_choose
            +chosen
            +statuses
            +choose(source, device) Notice | None
            +run(swaps, listener, sessions)
        }
        class Device {
            +label
            +kind
            +service
            +simulated(demo) Connector
        }
        class Sensor {
            +start(client, on_sample, now)
        }
        class TrainerSession {
            +wake()
            +use(client, report_battery)
        }
        class sensor_session {
            <<function>>
            start, on_sample, now → Session
        }
        class stay_connected {
            <<function>>
            connector, session, report
        }
        class Status {
            <<union>>
        }
        class Looking
        class Connected {
            +str name
            +str address
            +int | None battery_percent
        }
        class Retrying
        class DeviceError
        class DeviceNotFound
        class TrainerError
        class Trainer {
            +Capabilities capabilities
            +connect(client, on_data)$
            +apply(mode) Mode | Rejected
            +set_power(range, watts)
            +set_resistance(range, percent)
        }
        class start_heart_rate {
            <<function>>
            client, on_sample, now
        }
        class start_power_meter {
            <<function>>
            client, on_sample, now
        }
        class Cadence {
            +update(crank, at) rpm
        }
        class GattClient {
            <<protocol>>
            +name
            +address
            +read_gatt_char()
            +write_gatt_char()
            +start_notify()
        }
        class BleakClient
        class Demo {
            +trainer(on_disconnect)
            +strap(on_disconnect)
            +power_meter(on_disconnect)
        }
        class SimulatedTrainer
        class SimulatedStrap
        class SimulatedPowerMeter
        class IndoorBikeData
        class KnownDevice {
            +str address
            +str name
        }
        class Command {
            <<union>>
        }
    }

    RideWindow --> Ride : runs, looks at, passes keys on, chooses devices in
    RideWindow *-- Drawing
    RideWindow *-- "0..1" TargetEntry : dialog
    RideWindow *-- "0..1" DevicePicker : dialog
    RideWindow *-- "0..1" QuitQuestion : dialog
    RideWindow ..> Notice : shows
    RideWindow ..> Advertisement : seen by the scan
    Drawing *-- Canvas
    Drawing ..> Frame : draws
    Drawing ..> strip
    Frame *-- Screen
    Frame --> View : for the strip
    Screen ..> View : says
    Screen ..> Status : says
    DevicePicker o-- Section : from sections()
    DevicePicker --> Pick : highlighted
    Section *-- Row : one per device
    RideListener <|.. RideWindow
    Ride ..> RideListener : tells
    Ride --> Rig : runs, as its listener and sessions
    Rig --> KnownDevice : chosen, by Source
    Rig ..> RideControl : device_swapped
    Rig ..> stay_connected : one per device
    Rig --> Status : by Source
    Row --> "0..1" KnownDevice
    Ride *-- RideControl
    RideControl *-- Readings
    RideControl *-- PowerMatch
    RideControl *-- RideClock
    RideControl *-- PowerHistory
    RideControl *-- ScaledWorkout : at the rider's intensity
    RideControl ..> Write : hands out, one at a time
    RideControl ..> View
    RideControl ..> Rejected : takes back
    View --> Mode : wanted
    View o-- WorkoutView
    WorkoutView o-- "1..*" StepView : steps, as ridden
    StepView --> "0..1" Zone
    ScaledWorkout ..> WorkoutView : view
    ScaledWorkout --> Workout : in watts
    Workout o-- "1..*" RiddenStep : ridden
    Workout ..> Moment : at
    PowerMatch ..> Sample : trainer and power meter
    PowerMatch ..> Learning : reading
    PowerMatch ..> Correction : reading
    Correction --> Level
    RideControl --> Mode : wanted, confirmed, sent
    Ride *-- TrainerSession : its trainer's session
    Ride ..> sensor_session : its sensors' sessions
    TrainerSession --> RideControl : trainer_connected, next_write, write_finished, trainer_lost
    TrainerSession ..> Trainer : connects, one per use
    TrainerSession ..> Sample : Indoor Bike Data
    sensor_session ..> Sensor : starts
    sensor_session ..> GattClient : reads the battery
    Device <|-- Sensor
    Device ..> Demo : simulated
    Sensor ..> start_heart_rate : heart-rate strap
    Sensor ..> start_power_meter : power meter
    Readings ..> Source
    Readings ..> Sample
    Mode <|-- Free
    Mode <|-- Erg
    Mode <|-- Resistance
    Status <|-- Looking
    Status <|-- Connected
    Status <|-- Retrying
    stay_connected ..> Status : reports
    stay_connected ..> GattClient : opens
    stay_connected ..> DeviceError : retries
    DeviceError <|-- DeviceNotFound
    DeviceError <|-- TrainerError
    Trainer ..> TrainerError : raises
    Trainer ..> Rejected : returns
    Trainer --> GattClient
    Trainer *-- Capabilities
    Trainer ..> Command : sends
    Trainer ..> IndoorBikeData : parses
    start_heart_rate ..> GattClient
    start_power_meter ..> GattClient
    start_power_meter *-- Cadence
    Capabilities o-- "0..1" PowerRange
    Capabilities o-- "0..1" ResistanceRange
    GattClient <|.. BleakClient : real
    GattClient <|.. SimulatedTrainer : demo
    GattClient <|.. SimulatedStrap : demo
    GattClient <|.. SimulatedPowerMeter : demo
    Demo ..> SimulatedTrainer
    Demo ..> SimulatedStrap
    Demo ..> SimulatedPowerMeter
```
