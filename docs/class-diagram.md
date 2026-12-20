# Class diagram

- **UI**: the screen and its widgets (`tui.py`)
- **Core**: what the rider can ask for, independent of screen and Bluetooth (`modes.py`)
- **DeviceConnection**: the FTMS protocol and the links to real or simulated trainers (`trainer.py`, `ftms.py`,
  `simulator.py`, and `BleakClient` from the bleak library)

`Mode` and `Command` are type unions in the code, drawn here as inheritance because Mermaid has no union notation.

```mermaid
classDiagram
    namespace UI {
        class RideApp {
            -Mode wanted
            -Mode confirmed
            -stay_connected()
            -ride()
            -apply(trainer, mode)
        }
        class DevicePane {
            +show(devices)
            +show_none(reason)
        }
        class ConnectedDevice {
            +name
            +address
            +details
        }
        class Metric {
            +show(value)
        }
        class TargetInput {
            +ask(mode)
            +target()
        }
    }
    namespace Core {
        class Mode {
            <<union>>
        }
        class Free
        class Erg
        class Resistance
    }
    namespace DeviceConnection {
        class Trainer {
            +Capabilities capabilities
            +find(name)$
            +connect(client, on_data)$
            +set_power(range, watts)
            +set_resistance(range, percent)
        }
        class Capabilities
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
        class SimulatedTrainer
        class IndoorBikeData
        class ControlResponse
        class Command {
            <<union>>
        }
        class RequestControl
        class StartOrResume
        class SetTargetPower
        class SetTargetResistance
    }

    RideApp *-- DevicePane
    RideApp *-- Metric
    RideApp *-- TargetInput
    RideApp --> Mode : wanted, confirmed
    RideApp ..> Trainer : creates per connection
    RideApp ..> IndoorBikeData : displays
    DevicePane ..> ConnectedDevice
    Mode <|-- Free
    Mode <|-- Erg
    Mode <|-- Resistance
    Trainer --> GattClient
    Trainer *-- Capabilities
    Trainer ..> Command : sends
    Trainer ..> ControlResponse : receives
    Trainer ..> IndoorBikeData : parses
    Capabilities o-- "0..1" PowerRange
    Capabilities o-- "0..1" ResistanceRange
    GattClient <|.. BleakClient : real
    GattClient <|.. SimulatedTrainer : demo
    Command <|-- RequestControl
    Command <|-- StartOrResume
    Command <|-- SetTargetPower
    Command <|-- SetTargetResistance
```
