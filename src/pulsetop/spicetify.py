"""Instala y revisa la extensión mirror-likes.js de Spicetify.

La extensión copia cada ❤ de Spotify a una playlist normal, que es lo que
spotDL puede leer sin pedirte que inicies sesión.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from importlib import resources
from pathlib import Path

from .paths import NO_WINDOW

NOMBRE = "mirror-likes.js"
MARCA = "pulsetop:generado"
WINGET_ID = "Spicetify.Spicetify"
_RE_ID = re.compile(r'const\s+PLAYLIST_ID\s*=\s*"([^"]*)"')
_RE_EXT = re.compile(r"^\s*extensions\s*=\s*(.*)$", re.MULTILINE)


def ejecutable() -> str | None:
    encontrado = shutil.which("spicetify")
    if encontrado:
        return encontrado
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        candidato = Path(os.environ["LOCALAPPDATA"]) / "spicetify" / "spicetify.exe"
    else:
        candidato = Path.home() / ".spicetify" / "spicetify"
    return str(candidato) if candidato.exists() else None


def _correr(args: list[str], timeout: float = 30) -> subprocess.CompletedProcess:
    exe = ejecutable()
    if not exe:
        raise FileNotFoundError("Spicetify no está instalado")
    return subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, creationflags=NO_WINDOW)


def version() -> str | None:
    try:
        r = _correr(["-v"], timeout=10)
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() or None


def dir_config() -> Path | None:
    if os.name == "nt" and os.environ.get("APPDATA"):
        candidato = Path(os.environ["APPDATA"]) / "spicetify"
    else:
        candidato = Path.home() / ".config" / "spicetify"
    if candidato.is_dir():
        return candidato
    try:
        r = _correr(["path", "userdata"], timeout=10)
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None
    lineas = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    return Path(lineas[-1]) if lineas and Path(lineas[-1]).is_dir() else None


def renderizar(playlist_id: str, sync_completo: bool) -> str:
    plantilla = resources.files("pulsetop").joinpath("assets", NOMBRE).read_text(encoding="utf-8")
    return (plantilla.replace("__PLAYLIST_ID__", playlist_id)
                     .replace("__FULL_SYNC__", "true" if sync_completo else "false"))


def _extensiones_activas(carpeta: Path) -> list[str]:
    ini = carpeta / "config-xpui.ini"
    if not ini.is_file():
        return []
    m = _RE_EXT.search(ini.read_text(encoding="utf-8", errors="replace"))
    if not m:
        return []
    return [e.strip() for e in m.group(1).split("|") if e.strip()]


def estado(playlist_id: str | None) -> dict:
    exe = ejecutable()
    info = {"instalado": bool(exe), "version": version() if exe else None, "extension": False,
            "activada": False, "id": None, "coincide": False, "generada_por_pulsetop": False}
    carpeta = dir_config()
    if not carpeta:
        return info
    js = carpeta / "Extensions" / NOMBRE
    if js.is_file():
        texto = js.read_text(encoding="utf-8", errors="replace")
        info["extension"] = True
        m = _RE_ID.search(texto)
        info["id"] = m.group(1) if m else None
        info["coincide"] = bool(playlist_id) and info["id"] == playlist_id
        info["generada_por_pulsetop"] = MARCA in texto
    info["activada"] = NOMBRE in _extensiones_activas(carpeta)
    return info


def id_instalado() -> str | None:
    """ID de playlist de un mirror-likes.js ya instalado (para el asistente)."""
    return estado(None)["id"]


def instalar(playlist_id: str, sync_completo: bool = False, aplicar: bool = False) -> list[str]:
    """Escribe la extensión, la activa y (si se pide) aplica Spicetify.

    Devuelve las líneas de lo que ha hecho. `spicetify apply` reinicia Spotify.
    """
    if not playlist_id:
        raise ValueError("Falta el ID de la playlist")
    carpeta = dir_config()
    if not carpeta:
        raise FileNotFoundError("No encuentro la carpeta de Spicetify (¿está instalado?)")
    hecho = []
    extensiones = carpeta / "Extensions"
    extensiones.mkdir(parents=True, exist_ok=True)
    destino = extensiones / NOMBRE
    if destino.is_file() and MARCA not in destino.read_text(encoding="utf-8", errors="replace"):
        copia = destino.with_suffix(".js.bak")
        if not copia.exists():
            shutil.copy2(destino, copia)
            hecho.append(f"Copia de tu versión anterior en {copia}")
    destino.write_text(renderizar(playlist_id, sync_completo), encoding="utf-8")
    hecho.append(f"Extensión escrita en {destino}")

    if NOMBRE not in _extensiones_activas(carpeta):
        r = _correr(["config", "extensions", NOMBRE])
        hecho.append(f"spicetify config extensions {NOMBRE}: {(r.stdout or r.stderr).strip()}")

    if aplicar:
        # La primera vez Spicetify necesita hacer copia de Spotify antes de parchearlo.
        backup = carpeta / "Backup"
        orden = ["apply"] if backup.is_dir() and any(backup.iterdir()) else ["backup", "apply"]
        r = _correr(orden, timeout=300)
        salida = (r.stdout + r.stderr).strip()
        hecho.append(f"spicetify {' '.join(orden)} (código {r.returncode})")
        if salida:
            hecho.append(salida[-800:])
    return hecho
