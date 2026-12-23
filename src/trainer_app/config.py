"""The config file: the rider's own settings, written by hand."""

import configparser
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


class ConfigError(ValueError):
    """The config file is there but cannot be read: the app stops rather than run without a setting."""


@dataclass(frozen=True)
class Settings:
    ftp: int | None


def config_path(environ: Mapping[str, str], windows: bool) -> Path:
    if windows:
        base = Path(environ["APPDATA"])
    elif "XDG_CONFIG_HOME" in environ:
        base = Path(environ["XDG_CONFIG_HOME"])
    else:
        base = Path(environ["HOME"]) / ".config"
    return base / "trainer_app" / "config.ini"


def read_settings(path: Path) -> Settings:
    parser = configparser.ConfigParser()
    try:
        parser.read(path)
    except configparser.Error as error:
        raise ConfigError(f"{path}: not an INI file: {error.message}") from error
    if not parser.has_option("rider", "ftp"):
        return Settings(ftp=None)
    value = parser["rider"]["ftp"]
    if not (value.isascii() and value.isdigit() and int(value) > 0):
        raise ConfigError(f"{path}: ftp in [rider] must be a positive whole number of watts, not {value!r}")
    return Settings(ftp=int(value))
