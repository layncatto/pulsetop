"""Comprobaciones de que todas las piezas están en su sitio, y descarga de binarios."""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from importlib import metadata
from pathlib import Path

from . import arranque, paths, spicetify, syncthing
from .config import Config


@dataclass
class Chequeo:
    nombre: str
    estado: str  # "ok" | "aviso" | "mal"
    detalle: str
    arreglo: str = ""

    def como_dict(self) -> dict:
        return asdict(self)


def _version(paquete: str) -> str | None:
    try:
        return metadata.version(paquete)
    except metadata.PackageNotFoundError:
        return None


def _binario(nombre: str) -> str | None:
    """Igual que spotDL: en el PATH o en su carpeta (~/.spotdl)."""
    en_path = shutil.which(nombre)
    if en_path:
        return en_path
    local = paths.spotdl_dir() / (nombre + (".exe" if os.name == "nt" else ""))
    return str(local) if local.is_file() else None


def ffmpeg() -> str | None:
    return _binario("ffmpeg")


def deno() -> str | None:
    return _binario("deno")


def descargar_binarios(eco=print) -> None:
    """Descarga ffmpeg y deno con spotDL si faltan (deno: YouTube lo exige a yt-dlp)."""
    for nombre, ya, opcion in (("ffmpeg", ffmpeg, "--download-ffmpeg"), ("deno", deno, "--download-deno")):
        if ya():
            eco(f"  {nombre}: ya está ({ya()})")
            continue
        eco(f"  {nombre}: descargando con spotDL...")
        r = subprocess.run([paths.python_exe(), "-m", "spotdl", opcion], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=paths.NO_WINDOW)
        eco(f"  {nombre}: {'listo' if ya() else 'falló: ' + (r.stdout + r.stderr).strip()[-300:]}")


def tareas_antiguas() -> list[str]:
    """Tareas programadas que ya lanzan spotDL (sincronizarían dos veces)."""
    if os.name != "nt":
        return []
    try:
        r = subprocess.run(["schtasks", "/Query", "/FO", "CSV", "/V"], capture_output=True,
                           text=True, errors="replace", timeout=30, creationflags=paths.NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return []
    nombres = set()
    for fila in csv.reader(io.StringIO(r.stdout)):
        if len(fila) > 1 and any("spotdl" in c.lower() for c in fila[2:]) and "pulsetop" not in fila[1].lower():
            nombres.add(fila[1].lstrip("\\"))
    return sorted(nombres)


def _query_del_fichero(ruta: Path) -> list[str]:
    try:
        return json.loads(ruta.read_text(encoding="utf-8")).get("query", [])
    except (OSError, ValueError):
        return []


def diagnosticar(cfg: Config, lento: bool = True) -> list[Chequeo]:
    c: list[Chequeo] = []

    v_spotdl, v_ytdlp = _version("spotdl"), _version("yt-dlp")
    c.append(Chequeo("spotDL", "ok" if v_spotdl else "mal", v_spotdl or "no instalado",
                     "" if v_spotdl else "Reinstala PulseTop con install.ps1"))
    c.append(Chequeo("yt-dlp", "ok" if v_ytdlp else "mal", v_ytdlp or "no instalado"))
    c.append(Chequeo("Python", "ok", sys.version.split()[0]))
    for nombre, ruta in (("ffmpeg", ffmpeg()), ("deno", deno())):
        c.append(Chequeo(nombre, "ok" if ruta else "mal", ruta or "no encontrado",
                         "" if ruta else "pulsetop configurar (lo descarga)"))

    # Configuración
    faltan = cfg.faltan()
    c.append(Chequeo("Configuración", "mal" if faltan else "ok",
                     "falta: " + ", ".join(faltan) if faltan else "completa",
                     "pulsetop configurar" if faltan else ""))
    if cfg.music_dir:
        existe = Path(cfg.music_dir).is_dir()
        c.append(Chequeo("Carpeta de música", "ok" if existe else "mal", cfg.music_dir,
                         "" if existe else "Crea la carpeta o cambia la ruta"))
    fichero = Path(cfg.sync_file)
    if fichero.is_file():
        query = _query_del_fichero(fichero)
        if cfg.playlist_id and not any(cfg.playlist_id in q for q in query):
            c.append(Chequeo("Fichero .spotdl", "aviso", f"{fichero} sigue otra consulta: {query}",
                             "Cambia la playlist o usa otro fichero .spotdl"))
        else:
            c.append(Chequeo("Fichero .spotdl", "ok", str(fichero)))
    else:
        c.append(Chequeo("Fichero .spotdl", "aviso", f"{fichero} no existe aún",
                         "Se crea en la primera sincronización"))

    # Spicetify
    if cfg.spicetify_enabled:
        e = spicetify.estado(cfg.playlist_id)
        if not e["instalado"]:
            c.append(Chequeo("Spicetify", "mal", "no instalado",
                             f"winget install {spicetify.WINGET_ID} y luego pulsetop spicetify --aplicar"))
        elif not (e["extension"] and e["activada"]):
            c.append(Chequeo("Spicetify", "mal", f"{spicetify.NOMBRE} no está instalada o activada",
                             "pulsetop spicetify --aplicar"))
        elif not e["coincide"]:
            c.append(Chequeo("Spicetify", "aviso", f"la extensión apunta a la playlist {e['id']}",
                             "pulsetop spicetify --aplicar"))
        else:
            c.append(Chequeo("Spicetify", "ok", f"{e['version'] or ''} · {spicetify.NOMBRE} activa".strip(" ·")))

    # Syncthing
    if cfg.syncthing_enabled and cfg.music_dir:
        r = syncthing.resumen(cfg.music_dir, cfg.syncthing_folder_id)
        if not r["instalado"]:
            c.append(Chequeo("Syncthing", "mal", r.get("detalle", ""), f"winget install {syncthing.WINGET_ID}"))
        elif not r["vivo"]:
            c.append(Chequeo("Syncthing", "mal", r.get("detalle", ""), "Arranca Syncthing"))
        elif not r["carpeta"]:
            c.append(Chequeo("Syncthing", "mal", r.get("detalle", ""), "pulsetop configurar (la comparte)"))
        else:
            moviles = ", ".join(f"{d['nombre']} {d['completado']}%" for d in r["dispositivos"]) or "sin dispositivos"
            c.append(Chequeo("Syncthing", "ok" if r["dispositivos"] else "aviso",
                             f"«{r['carpeta']['label']}» → {moviles}"))

    # Arranque y duplicados
    if os.name == "nt":
        c.append(Chequeo("Arranque con Windows", "ok" if arranque.activado() else "aviso",
                         "activado" if arranque.activado() else "desactivado", "pulsetop arranque on"))
        if lento:
            viejas = tareas_antiguas()
            if viejas:
                c.append(Chequeo("Tareas antiguas", "aviso",
                                 "ya lanzan spotDL: " + ", ".join(viejas),
                                 "Desactívalas en el Programador de tareas para no sincronizar dos veces"))
    return c
