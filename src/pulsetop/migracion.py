"""Llevarse PulseTop a otro PC: exportar a un .zip e importarlo allí.

El zip lleva tu config, el fichero .spotdl (lo que ya está descargado) y la
config de spotDL. Con --con-syncthing también la identidad de Syncthing
(cert.pem, key.pem, config.xml): el PC nuevo será el mismo dispositivo para
el móvil y no habrá que volver a emparejar. La música NO va en el zip:
Syncthing la trae desde el móvil.

El zip contiene tokens y claves: trátalo como una contraseña.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import zipfile
from pathlib import Path

from . import __version__, config, paths, syncthing

FICHEROS_SYNCTHING = ("config.xml", "cert.pem", "key.pem", "https-cert.pem", "https-key.pem")


def exportar(destino: Path, con_syncthing: bool = False, eco=print) -> Path:
    cfg = config.cargar()
    destino = destino.with_suffix(".zip") if destino.suffix.lower() != ".zip" else destino
    manifiesto = {"pulsetop": __version__, "creado": dt.datetime.now().isoformat(timespec="seconds"),
                  "rutas": {"music_dir": cfg.music_dir, "sync_file": cfg.sync_file}, "incluye": []}
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("pulsetop/config.json", json.dumps(cfg.publica(), indent=2, ensure_ascii=False))
        manifiesto["incluye"].append("config de PulseTop")
        if paths.state_file().is_file():
            z.write(paths.state_file(), "pulsetop/historial.json")
        fichero = Path(cfg.sync_file)
        if fichero.is_file():
            z.write(fichero, "spotdl/sync.spotdl")
            manifiesto["incluye"].append(f"fichero .spotdl ({fichero.name})")
        conf_spotdl = paths.spotdl_dir() / "config.json"
        if conf_spotdl.is_file():
            z.write(conf_spotdl, "spotdl/config.json")
            manifiesto["incluye"].append("config de spotDL")
        if con_syncthing:
            xml = syncthing.config_xml()
            if not xml:
                raise FileNotFoundError("No encuentro la config de Syncthing")
            for nombre in FICHEROS_SYNCTHING:
                if (xml.parent / nombre).is_file():
                    z.write(xml.parent / nombre, f"syncthing/{nombre}")
            manifiesto["incluye"].append("identidad y config de Syncthing")
        z.writestr("manifiesto.json", json.dumps(manifiesto, indent=2, ensure_ascii=False))
    for linea in manifiesto["incluye"]:
        eco(f"  + {linea}")
    eco(f"Exportado a {destino}")
    eco("Ojo: lleva tokens (y claves de Syncthing si las incluiste). No lo subas a ningún sitio público.")
    return destino


def _copia_de_seguridad(ruta: Path) -> Path | None:
    if not ruta.exists():
        return None
    copia = ruta.with_name(f"{ruta.name}.antes-de-pulsetop-{dt.datetime.now():%Y%m%d-%H%M%S}")
    (shutil.copytree if ruta.is_dir() else shutil.copy2)(ruta, copia)
    return copia


def importar(origen: Path, music_dir: str | None = None, sync_file: str | None = None,
             con_syncthing: bool = False, eco=print) -> config.Config:
    with zipfile.ZipFile(origen) as z:
        nombres = set(z.namelist())
        manifiesto = json.loads(z.read("manifiesto.json")) if "manifiesto.json" in nombres else {}
        viejo = json.loads(z.read("pulsetop/config.json"))

        cfg = config.cargar()  # conserva el token y el puerto de este PC
        cambios = {k: v for k, v in viejo.items() if k in config.EDITABLES}
        if music_dir:
            cambios["music_dir"] = music_dir
        if sync_file:
            cambios["sync_file"] = sync_file
        # Syncthing en el PC nuevo puede dar otro ID a la carpeta: que la busque por ruta.
        cambios["syncthing_folder_id"] = ""
        config.aplicar_cambios(cfg, cambios)

        if not Path(cfg.music_dir).parent.exists():
            raise FileNotFoundError(f"La ruta de música {cfg.music_dir} no existe en este PC. "
                                    "Indica otra con --musica")
        Path(cfg.music_dir).mkdir(parents=True, exist_ok=True)

        if "spotdl/sync.spotdl" in nombres:
            destino = Path(cfg.sync_file)
            destino.parent.mkdir(parents=True, exist_ok=True)
            if copia := _copia_de_seguridad(destino):
                eco(f"  copia del .spotdl anterior en {copia}")
            destino.write_bytes(z.read("spotdl/sync.spotdl"))
            eco(f"  + fichero .spotdl en {destino}")
        if "spotdl/config.json" in nombres:
            destino = paths.spotdl_dir() / "config.json"
            destino.parent.mkdir(parents=True, exist_ok=True)
            if copia := _copia_de_seguridad(destino):
                eco(f"  copia de la config de spotDL anterior en {copia}")
            destino.write_bytes(z.read("spotdl/config.json"))
            eco(f"  + config de spotDL en {destino}")
        if "pulsetop/historial.json" in nombres and not paths.state_file().exists():
            paths.state_file().write_bytes(z.read("pulsetop/historial.json"))

        if con_syncthing:
            _importar_syncthing(z, nombres, eco)

        config.guardar(cfg)
        eco(f"  + config de PulseTop (exportada el {manifiesto.get('creado', '?')})")
        return cfg


def _importar_syncthing(z: zipfile.ZipFile, nombres: set[str], eco) -> None:
    if "syncthing/cert.pem" not in nombres:
        raise FileNotFoundError("El zip no trae Syncthing (expórtalo con --con-syncthing)")
    actual = syncthing.Syncthing.descubrir()
    if actual and actual.vivo():
        raise RuntimeError("Para la identidad de Syncthing, ciérralo antes (icono de la bandeja → Exit) "
                           "y vuelve a importar.")
    xml = syncthing.config_xml()
    if xml:
        carpeta = xml.parent
    elif os.environ.get("LOCALAPPDATA"):
        carpeta = Path(os.environ["LOCALAPPDATA"]) / "Syncthing"
    else:
        carpeta = Path.home() / ".local" / "state" / "syncthing"
    if carpeta.exists():
        copia = _copia_de_seguridad(carpeta)
        eco(f"  copia de tu Syncthing actual en {copia}")
    carpeta.mkdir(parents=True, exist_ok=True)
    for nombre in FICHEROS_SYNCTHING:
        if f"syncthing/{nombre}" in nombres:
            (carpeta / nombre).write_bytes(z.read(f"syncthing/{nombre}"))
    eco(f"  + identidad de Syncthing en {carpeta}")
    eco("  IMPORTANTE: no tengas el PC viejo y el nuevo encendidos con Syncthing a la vez.")
    eco("  Al arrancar Syncthing, revisa en su web las rutas de las carpetas que no existan en este PC.")
