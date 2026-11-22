"""Dónde guarda PulseTop sus cosas.

Con la variable de entorno PULSETOP_HOME todo va a esa carpeta (modo portátil
y pruebas); si no, se usan las carpetas normales de cada sistema.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP = "pulsetop"

# CREATE_NO_WINDOW: que los procesos hijos no abran una consola cuando
# PulseTop corre en la bandeja (sin consola propia).
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _override() -> Path | None:
    valor = os.environ.get("PULSETOP_HOME")
    return Path(valor).expanduser() if valor else None


def _crear(carpeta: Path) -> Path:
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def config_dir() -> Path:
    base = _override()
    if base:
        return _crear(base / "config")
    if os.name == "nt":
        raiz = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        raiz = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return _crear(raiz / APP)


def data_dir() -> Path:
    base = _override()
    if base:
        return _crear(base / "data")
    if os.name == "nt":
        raiz = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        raiz = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return _crear(raiz / APP)


def logs_dir() -> Path:
    return _crear(data_dir() / "logs")


def config_file() -> Path:
    return config_dir() / "config.json"


def state_file() -> Path:
    return data_dir() / "historial.json"


def spotdl_dir() -> Path:
    """Carpeta de spotDL (config, ffmpeg, deno), con el mismo criterio que spotDL."""
    if os.name != "nt":
        xdg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "spotdl"
        if xdg.exists():
            return xdg
    return Path.home() / ".spotdl"


def python_exe() -> str:
    """Intérprete de consola del entorno de PulseTop.

    Desde la bandeja corremos con pythonw.exe, que no entrega bien la salida
    a los hijos; para lanzar spotDL usamos el python.exe de al lado.
    """
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        consola = exe.with_name("python.exe")
        if consola.exists():
            return str(consola)
    return str(exe)
