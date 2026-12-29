# Class diagram

- **UI**: the screen and its widgets, which draw the ride's view and pass on the rider's keys (`tui.py`)
- **RideWiring**: the one place that wires the rig, the trainer session and the ride control together, with the 1 s tick;
  no UI (`ride.py`)
- **Core**: what the rider can ask for, which source each metric shows, power match, power zones, workouts and riding
  them, riding as a whole (what the trainer is sent and the facts a front end shows), and the device picker's rows,
  independent of screen and Bluetooth (`modes.py`, `readings.py`, `power_match.py`, `power_zone.py`, `workout.py`,
  `intervals_text.py`, `workout_ride.py`, `ride_control.py`, `picker.py`)
- **DeviceConnection**: what each device is, the rig (the devices in use, swapped one pick at a time), which ones are
  remembered, keeping each device connected, keeping the trainer at the ride's target, the sensors' samples, the FTMS,
  Heart Rate and Cycling Power protocols, and the links to real or simulated devices (`devices.py`, `rig.py`,
  `remembered.py`, `link.py`, `bluetooth.py`, `trainer.py`, `trainer_session.py`,
  `sensors.py`, `ftms.py`, `hrs.py`, `cps.py`, `simulator.py`, and `BleakClient` from the bleak
  library)

`Mode`, `Status` and `Command` are type unions in the code, drawn here as inheritance because Mermaid has no union
notation. `stay_connected`, `sensors.session` and the sensors' `start_*` are functions, drawn as classes. `devices.py` holds one `Device` for
the trainer (`TRAINER`) and one `Sensor` per sensor (`SENSORS`); `DEVICES` has them all, by `Source`.

```mermaid
classDiagram
    namespace UI {
        class RideApp {
            +ride_changed()
            +devices_changed()
            +tell(notice)
            -paint()
        }
        class DevicePane {
            +show(statuses)
        }
        class DevicePicker {
            +show_rows()
        }
        class Metric {
            +show(value)
            +show_text(text)
        }
        class TargetInput {
            +ask(mode)
            +target()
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
        class RideControl {
            -Mode wanted
            -Mode confirmed
            -Mode sent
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
            +pending
            +matched
            +shown
            +trainer_power_w
            +show_trainer_power
            +power_graph
            +match
            +workout
            +workout_done
            +power_adjustable
            +resistance_adjustable
        }
        class WorkoutView {
            +name
            +duration_s
            +steps
            +step_index
            +elapsed_s
            +interval_left_s
            +ending_soon
            +paused
            +intensity_percent
            +target_w
            +target_percent_ftp
            +in_target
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
        class Advertisement {
            +str address
            +str name
            +int rssi
        }
        class Row {
            +KnownDevice device
            +str note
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
            +matched
            +record(at, mode, trainer, power_meter)
            +target(wanted, at) int
            +wanted_for(trainer_w) int
            +reading() Learning | Correction | None
            +toggle()
        }
        class WorkoutRide {
            +intensity_percent
            +follows_erg
            +record(at, shown)
            +nudge_intensity(up)
            +nudge_resistance(up, trainer_step_percent)
            +ride_resistance(percent)
            +follow_in_erg()
            +toggle_pause(at)
            +wanted(at) Mode | None
            +view(at) WorkoutView | None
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
            +use(client, describe_device)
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
        class Connected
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

    RideApp *-- DevicePane
    RideApp *-- "0..1" DevicePicker : while choosing
    RideApp --> Ride : runs, paints, passes keys on
    RideListener <|.. RideApp
    Ride ..> RideListener : tells
    Ride --> Rig : runs, as its listener and sessions
    DevicePicker --> Ride : chooses in
    Rig --> KnownDevice : chosen, by Source
    Rig ..> RideControl : device_swapped
    Rig ..> stay_connected : one per device
    Rig --> Status : by Source
    DevicePicker ..> Row : one per device, from section()
    DevicePicker ..> Advertisement : seen by the scan
    Row --> "0..1" KnownDevice
    RideApp *-- Metric
    RideApp *-- TargetInput
    Ride *-- RideControl
    RideApp ..> View : shows
    RideApp ..> Notice : shows
    RideControl *-- Readings
    RideControl *-- PowerMatch
    RideControl *-- "0..1" WorkoutRide
    RideControl ..> Write : hands out, one at a time
    RideControl ..> View
    RideControl ..> Rejected : takes back
    View --> Mode : wanted
    View o-- "0..1" WorkoutView
    WorkoutView o-- "1..*" StepView : steps, as ridden
    StepView --> "0..1" Zone
    WorkoutRide ..> WorkoutView : view
    WorkoutRide --> Workout : in watts
    WorkoutRide ..> Sample : power and cadence shown
    WorkoutRide ..> Mode : wanted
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
    DevicePane ..> Status
    DevicePane ..> Device : label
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
