import re
from pathlib import Path

import pytest

from trainer_app.config import ConfigError, Settings, config_path, read_settings


def test_the_config_file_is_under_xdg_config_home_when_it_is_set() -> None:
    environ = {"XDG_CONFIG_HOME": "/rider/conf", "HOME": "/home/rider"}
    assert config_path(environ, windows=False) == Path("/rider/conf/trainer_app/config.ini")


def test_the_config_file_is_under_dot_config_in_home_when_xdg_config_home_is_not_set() -> None:
    assert config_path({"HOME": "/home/rider"}, windows=False) == Path("/home/rider/.config/trainer_app/config.ini")


def test_the_config_file_is_under_appdata_on_windows() -> None:
    environ = {"APPDATA": "/users/rider/appdata/roaming", "XDG_CONFIG_HOME": "/rider/conf"}
    assert config_path(environ, windows=True) == Path("/users/rider/appdata/roaming/trainer_app/config.ini")


def test_without_a_config_file_there_is_no_ftp(tmp_path: Path) -> None:
    assert read_settings(tmp_path / "config.ini") == Settings(ftp=None)


def _config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.ini"
    path.write_text(text)
    return path


def test_the_ftp_is_read_from_the_rider_section(tmp_path: Path) -> None:
    assert read_settings(_config(tmp_path, "[rider]\nftp = 250\n")) == Settings(ftp=250)


@pytest.mark.parametrize("text", ["", "[devices]\ntrainer = AA:BB\n", "[rider]\nname = Rider\n"])
def test_without_a_rider_section_or_an_ftp_in_it_there_is_no_ftp(tmp_path: Path, text: str) -> None:
    assert read_settings(_config(tmp_path, text)) == Settings(ftp=None)


@pytest.mark.parametrize("value", ["abc", "250.5", "0", "-200", ""])
def test_an_ftp_that_is_not_a_positive_whole_number_is_an_error_naming_the_file_and_the_value(
    tmp_path: Path, value: str
) -> None:
    path = _config(tmp_path, f"[rider]\nftp = {value}\n")
    with pytest.raises(ConfigError) as error:
        read_settings(path)
    assert str(error.value) == f"{path}: ftp in [rider] must be a positive whole number of watts, not {value!r}"


def test_a_file_that_is_not_ini_is_an_error_naming_the_file(tmp_path: Path) -> None:
    path = _config(tmp_path, "ftp = 250\n")
    with pytest.raises(ConfigError, match=f"^{re.escape(str(path))}: not an INI file: "):
        read_settings(path)
