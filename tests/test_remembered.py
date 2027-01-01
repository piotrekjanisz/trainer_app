from pathlib import Path

import pytest

from trainer_app.devices.remembered import KnownDevice, load, save, state_path
from trainer_app.riding.readings import Source


def test_the_devices_file_is_under_xdg_state_home_when_it_is_set() -> None:
    environ = {"XDG_STATE_HOME": "/rider/state", "HOME": "/home/rider"}
    assert state_path(environ, windows=False) == Path("/rider/state/trainer_app/devices.json")


def test_the_devices_file_is_under_dot_local_state_in_home_when_xdg_state_home_is_not_set() -> None:
    assert state_path({"HOME": "/home/rider"}, windows=False) == Path(
        "/home/rider/.local/state/trainer_app/devices.json"
    )


def test_the_devices_file_is_under_localappdata_on_windows() -> None:
    environ = {"LOCALAPPDATA": "/users/rider/appdata/local", "XDG_STATE_HOME": "/rider/state"}
    assert state_path(environ, windows=True) == Path("/users/rider/appdata/local/trainer_app/devices.json")


def test_on_windows_without_localappdata_the_devices_file_is_under_appdata_local_in_the_user_profile() -> None:
    environ = {"USERPROFILE": "/users/rider"}
    assert state_path(environ, windows=True) == Path("/users/rider/AppData/Local/trainer_app/devices.json")


def test_devices_saved_are_loaded_again_by_address_and_name(tmp_path: Path) -> None:
    path = tmp_path / "trainer_app" / "devices.json"
    devices = {
        Source.TRAINER: KnownDevice("AA:BB:CC:DD:EE:FF", "SUITO 123"),
        Source.HEART_RATE_STRAP: KnownDevice("11:22:33:44:55:66", "Polar H10"),
    }
    save(path, devices)
    assert load(path) == devices


def test_without_the_file_nothing_is_remembered(tmp_path: Path) -> None:
    assert load(tmp_path / "devices.json") == {}


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        '{"trainer": "AA:BB"}',
        '{"trainer": {"name": "SUITO"}}',
        '{"bike": {"address": "AA:BB", "name": "SUITO"}}',
        '{"trainer": {"address": 7, "name": "SUITO"}}',
    ],
)
def test_an_unreadable_file_remembers_nothing(tmp_path: Path, text: str) -> None:
    path = tmp_path / "devices.json"
    path.write_text(text)
    assert load(path) == {}


def test_a_file_that_cannot_be_opened_remembers_nothing(tmp_path: Path) -> None:
    assert load(tmp_path) == {}  # a directory
