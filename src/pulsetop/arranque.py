"""Arrancar PulseTop (la bandeja) al iniciar sesión en Windows.

Usa un acceso directo en la carpeta Inicio del usuario: no necesita
administrador, a diferencia de una tarea programada creada elevada.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .paths import NO_WINDOW

ACCESO = "PulseTop.lnk"


def carpeta_inicio() -> Path | None:
    if os.name != "nt" or not os.environ.get("APPDATA"):
        return None
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def ejecutable_gui() -> Path | None:
    junto = Path(sys.executable).parent / "pulsetopw.exe"
    if junto.exists():
        return junto
    encontrado = shutil.which("pulsetopw")
    return Path(encontrado) if encontrado else None


def activado() -> bool:
    carpeta = carpeta_inicio()
    return bool(carpeta and (carpeta / ACCESO).exists())


def activar() -> Path:
    carpeta = carpeta_inicio()
    if carpeta is None:
        raise OSError("El arranque automático solo está implementado en Windows")
    exe = ejecutable_gui()
    if exe is None:
        raise FileNotFoundError("No encuentro pulsetopw.exe (¿PulseTop está instalado con uv?)")
    carpeta.mkdir(parents=True, exist_ok=True)
    acceso = carpeta / ACCESO
    # Rutas por variables de entorno: nada de pelearse con comillas en PowerShell.
    env = dict(os.environ, PULSETOP_LNK=str(acceso), PULSETOP_EXE=str(exe))
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:PULSETOP_LNK); "
              "$s.TargetPath = $env:PULSETOP_EXE; $s.WorkingDirectory = $env:USERPROFILE; "
              "$s.Description = 'PulseTop: tus likes de Spotify en el movil'; $s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                   env=env, check=True, capture_output=True, creationflags=NO_WINDOW)
    return acceso


def desactivar() -> None:
    carpeta = carpeta_inicio()
    if carpeta:
        (carpeta / ACCESO).unlink(missing_ok=True)
