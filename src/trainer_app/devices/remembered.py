"""Remembered devices: the trainer and sensors last picked, kept in a file the app writes (ADR 0004)."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from trainer_app.riding.readings import Source


@dataclass(frozen=True)
class KnownDevice:
    address: str  # to reconnect; on macOS, CoreBluetooth's per-machine UUID
    name: str  # to show


def state_path(environ: Mapping[str, str], windows: bool) -> Path:
    if windows and "LOCALAPPDATA" in environ:
        base = Path(environ["LOCALAPPDATA"])
    elif windows:  # LOCALAPPDATA is set on any Windows, but the app must not stop without it
        base = Path(environ["USERPROFILE"]) / "AppData" / "Local"
    elif "XDG_STATE_HOME" in environ:
        base = Path(environ["XDG_STATE_HOME"])
    else:
        base = Path(environ["HOME"]) / ".local" / "state"
    return base / "trainer_app" / "devices.json"


def load(path: Path) -> dict[Source, KnownDevice]:
    """Nothing, when the file is missing or cannot be read: the rider picks the devices again."""
    try:
        stored = json.loads(path.read_text())
        return {Source[key.upper()]: _device(value) for key, value in stored.items()}
    except OSError, UnicodeDecodeError, ValueError, KeyError, TypeError, AttributeError:
        return {}


def _device(stored: object) -> KnownDevice:
    match stored:
        case {"address": str(address), "name": str(name)}:
            return KnownDevice(address, name)
    raise ValueError(f"not a device: {stored!r}")


def save(path: Path, devices: Mapping[Source, KnownDevice]) -> None:
    stored = {
        source.name.lower(): {"address": device.address, "name": device.name} for source, device in devices.items()
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stored, indent=2) + "\n")
