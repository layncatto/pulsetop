"""Configuración de PulseTop: un JSON plano en la carpeta de config del usuario.

Nada personal vive en el código: playlist, rutas y horario están aquí, así
que el repositorio se puede publicar tal cual.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import paths

PLANTILLA_POR_DEFECTO = "{artist} - {title}.{output-ext}"
_RE_PLAYLIST = re.compile(r"playlist[/:]([A-Za-z0-9]{22})")
_RE_HORA = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


@dataclass
class Config:
    # Playlist pública de Spotify que spotDL sincroniza (la que llena mirror-likes.js).
    playlist_url: str = ""
    # Fichero .spotdl donde spotDL guarda qué tiene ya. Mejor fuera de Syncthing.
    sync_file: str = ""
    # Carpeta final de música: la que Syncthing lleva al móvil y Namida indexa.
    music_dir: str = ""
    filename_template: str = PLANTILLA_POR_DEFECTO
    daily_time: str = "10:00"
    update_ytdlp: bool = True
    log_retention_days: int = 30
    # Con estas canciones sin encontrar (o más) el resultado cuenta como aviso.
    max_lookup_errors: int = 3
    syncthing_enabled: bool = True
    # Vacío = se busca la carpeta de Syncthing cuya ruta es music_dir.
    syncthing_folder_id: str = ""
    spicetify_enabled: bool = True
    # Si es true, mirror-likes.js repasa todos tus ❤ al abrir Spotify y cada 30 min.
    spicetify_full_sync: bool = False
    notify_when_nothing_new: bool = False
    panel_port: int = 8765
    panel_token: str = ""

    def faltan(self) -> list[str]:
        """Campos imprescindibles que siguen vacíos."""
        huecos = []
        if not self.playlist_url and not Path(self.sync_file).is_file():
            huecos.append("playlist_url")
        if not self.music_dir:
            huecos.append("music_dir")
        return huecos

    @property
    def playlist_id(self) -> str | None:
        return id_de_playlist(self.playlist_url)

    def hora(self) -> tuple[int, int]:
        return validar_hora(self.daily_time)

    def publica(self) -> dict:
        """La config sin el token del panel (para mostrar o exportar)."""
        datos = asdict(self)
        datos.pop("panel_token", None)
        return datos


# Lo que se puede cambiar desde el panel web. Puerto y token, no.
EDITABLES = (
    "playlist_url",
    "sync_file",
    "music_dir",
    "filename_template",
    "daily_time",
    "update_ytdlp",
    "log_retention_days",
    "max_lookup_errors",
    "syncthing_enabled",
    "syncthing_folder_id",
    "spicetify_enabled",
    "spicetify_full_sync",
    "notify_when_nothing_new",
)


def id_de_playlist(texto: str) -> str | None:
    """Saca el ID de una URL/URI de playlist de Spotify."""
    m = _RE_PLAYLIST.search(texto or "")
    return m.group(1) if m else None


def validar_hora(texto: str) -> tuple[int, int]:
    m = _RE_HORA.match((texto or "").strip())
    if not m:
        raise ValueError(f"Hora no válida: {texto!r} (usa HH:MM, por ejemplo 10:00)")
    return int(m.group(1)), int(m.group(2))


def sync_file_por_defecto() -> str:
    return str(paths.data_dir() / "favoritas.spotdl")


def cargar() -> Config:
    ruta = paths.config_file()
    datos: dict = {}
    if ruta.exists():
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    conocidos = {f.name for f in fields(Config)}
    cfg = Config(**{k: v for k, v in datos.items() if k in conocidos})
    cambiada = False
    if not cfg.panel_token:
        cfg.panel_token = secrets.token_urlsafe(24)
        cambiada = True
    if not cfg.sync_file:
        cfg.sync_file = sync_file_por_defecto()
        cambiada = True
    if cambiada:
        guardar(cfg)
    return cfg


def guardar(cfg: Config) -> None:
    ruta = paths.config_file()
    texto = json.dumps(asdict(cfg), indent=2, ensure_ascii=False)
    # Escritura atómica: nunca dejar un config.json a medias.
    fd, tmp = tempfile.mkstemp(dir=ruta.parent, prefix=".config-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(texto + "\n")
        os.replace(tmp, ruta)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def aplicar_cambios(cfg: Config, cambios: dict) -> Config:
    """Valida y aplica cambios (del panel o del asistente). Lanza ValueError."""
    tipos = {f.name: type(getattr(Config(), f.name)) for f in fields(Config)}
    for clave, valor in cambios.items():
        if clave not in EDITABLES:
            raise ValueError(f"No se puede cambiar {clave!r}")
        tipo = tipos[clave]
        if tipo is bool:
            if isinstance(valor, str):
                valor = valor.strip().lower() in ("1", "true", "si", "sí", "yes", "on")
            valor = bool(valor)
        elif tipo is int:
            try:
                valor = int(valor)
            except (TypeError, ValueError):
                raise ValueError(f"{clave} tiene que ser un número") from None
            if valor < 0:
                raise ValueError(f"{clave} no puede ser negativo")
        else:
            valor = str(valor).strip().strip('"')
        setattr(cfg, clave, valor)

    validar_hora(cfg.daily_time)
    if cfg.playlist_url and not cfg.playlist_id:
        raise ValueError("La playlist tiene que ser un enlace de playlist de Spotify")
    if "{output-ext}" not in cfg.filename_template:
        raise ValueError("La plantilla de nombre tiene que acabar en .{output-ext}")
    return cfg
