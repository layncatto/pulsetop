"""La sincronización: actualizar yt-dlp, `spotdl sync`, contar fallos, avisar a Syncthing.

Es el antiguo spotdl_sync.ps1 pasado a Python, con los mismos códigos:
spotDL devuelve 0 aunque fallen canciones, así que el resultado real se saca
del fichero de errores y del log.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import historial, paths, syncthing
from .config import Config

CODIGOS = {
    0: "Todo bien",
    1: "spotDL se cayó entero (sin red, Spotify caído…)",
    2: "YouTube rechazó algunas descargas (control antibots o yt-dlp desfasado)",
    3: "Varias canciones sin encontrar o sin datos de Spotify",
    4: "No se ha sincronizado",
}
# Códigos tras los que no hace falta reintentar hoy.
CODIGOS_DEFINITIVOS = (0, 3)
# El 2 se reintenta pocas veces: el «confirma que no eres un bot» de YouTube suele
# pasarse a los minutos, pero insistir todo el día lo empeora.
INTENTOS_YOUTUBE = 3

_RE_ERROR = re.compile(r"^https://open\.spotify\.com/\S+ - (\w+): ")
_RE_PREVIO = re.compile(r"^\S.* generated an exception: ")
_RE_DESCARGADA = re.compile(r'^Downloaded "(.+)": ')
_RE_PROGRESO = re.compile(r"^(\d+)/(\d+) complete")
_RE_ENCONTRADAS = re.compile(r"^Found (\d+) songs in ")


class YaEnMarcha(RuntimeError):
    pass


@dataclass
class Progreso:
    fase: str = ""
    hechas: int = 0
    total: int = 0
    nuevas: int = 0


@dataclass
class Resultado:
    inicio: str
    fin: str = ""
    codigo: int = 0
    mensaje: str = ""
    nuevas: list[str] = field(default_factory=list)
    fallos: list[dict] = field(default_factory=list)
    total: int | None = None
    yt_dlp: str = ""
    log: str = ""
    origen: str = "manual"

    def como_dict(self) -> dict:
        return asdict(self)


# ── Piezas puras (fáciles de probar) ────────────────────────────────────────

def leer_fallos(errores: Path | None, lineas_log: list[str]) -> list[dict]:
    """Una entrada por canción fallida.

    spotDL guarda en --save-errors "https://open.spotify.com/track/... - Tipo: mensaje".
    Las que fallan antes de descargar no llegan ahí: solo imprime
    "<canción> generated an exception: ...", así que también miramos el log.
    """
    fallos = []
    if errores and errores.is_file():
        for linea in errores.read_text(encoding="utf-8", errors="replace").splitlines():
            m = _RE_ERROR.match(linea)
            if m:
                fallos.append({"tipo": m.group(1), "linea": linea.strip()})
    for linea in lineas_log:
        if _RE_PREVIO.match(linea):
            fallos.append({"tipo": "ErrorPrevio", "linea": linea.strip()})
    return fallos


def clasificar(fallos: list[dict], codigo_spotdl: int, max_sin_encontrar: int) -> int:
    if codigo_spotdl != 0:
        return 1
    descargas = sum(1 for f in fallos if f["tipo"] == "AudioProviderError")
    if descargas:
        return 2
    if len(fallos) - descargas >= max_sin_encontrar:
        return 3
    return 0


# ── Candado entre procesos (bandeja, panel y CLI no se pisan) ───────────────

class _Candado:
    def __init__(self, ruta: Path):
        self.ruta = ruta
        self._fh = None

    def adquirir(self) -> bool:
        self._fh = open(self.ruta, "a+")
        try:
            self._fh.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self._fh.close()
            self._fh = None
            return False

    def soltar(self) -> None:
        if not self._fh:
            return
        try:
            self._fh.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh, fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None


def _ruta_candado() -> Path:
    return paths.data_dir() / "sync.lock"


def hay_otra_en_marcha() -> bool:
    candado = _Candado(_ruta_candado())
    if candado.adquirir():
        candado.soltar()
        return False
    return True


# ── Ejecución ───────────────────────────────────────────────────────────────

def _entorno() -> dict:
    env = dict(os.environ)
    # Python escribe en UTF-8 y lo leemos como UTF-8: títulos con acentos o en japonés.
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    # rich (la consola de spotDL) corta las líneas a 80 columnas.
    env["COLUMNS"] = "200"
    return env


def _ejecutar(args: list[str], log, al_linea: Callable[[str], None] | None = None,
              cwd: Path | None = None) -> int:
    proc = subprocess.Popen(
        args, cwd=cwd, env=_entorno(), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=paths.NO_WINDOW,
    )
    assert proc.stdout is not None
    for cruda in proc.stdout:
        linea = cruda.rstrip()
        if not linea:
            continue
        if not _RE_PROGRESO.match(linea):  # "4/32 complete" repetido no aporta al log
            log.write(linea + "\n")
            log.flush()
        if al_linea:
            al_linea(linea)
    return proc.wait()


def version_ytdlp() -> str:
    try:
        r = subprocess.run([paths.python_exe(), "-m", "yt_dlp", "--version"], capture_output=True,
                           text=True, timeout=60, creationflags=paths.NO_WINDOW)
        return r.stdout.strip() or "?"
    except (OSError, subprocess.TimeoutExpired):
        return "?"


def _limpiar_logs(dias: int) -> None:
    limite = dt.datetime.now() - dt.timedelta(days=max(dias, 1))
    for f in paths.logs_dir().iterdir():
        try:
            if f.is_file() and dt.datetime.fromtimestamp(f.stat().st_mtime) < limite:
                f.unlink()
        except OSError:
            pass


def sincronizar(cfg: Config, origen: str = "manual",
                al_avanzar: Callable[[Progreso], None] | None = None,
                al_linea: Callable[[str], None] | None = None) -> Resultado:
    candado = _Candado(_ruta_candado())
    if not candado.adquirir():
        raise YaEnMarcha("Ya hay una sincronización en marcha.")
    try:
        return _sincronizar(cfg, origen, al_avanzar, al_linea)
    finally:
        candado.soltar()


def _sincronizar(cfg, origen, al_avanzar, al_linea) -> Resultado:
    ahora = dt.datetime.now()
    sello = ahora.strftime("%Y-%m-%d_%H%M%S")
    ruta_log = paths.logs_dir() / f"sync_{sello}.log"
    ruta_errores = paths.logs_dir() / f"errores_{sello}.txt"
    res = Resultado(inicio=ahora.isoformat(timespec="seconds"), log=ruta_log.name, origen=origen)
    prog = Progreso(fase="Empezando")
    py = paths.python_exe()

    def avanzar(fase: str | None = None) -> None:
        if fase:
            prog.fase = fase
        if al_avanzar:
            al_avanzar(prog)

    with open(ruta_log, "a", encoding="utf-8") as log:
        def apuntar(texto: str) -> None:
            log.write(f"[{dt.datetime.now():%H:%M:%S}] {texto}\n")
            log.flush()

        def terminar(codigo: int, detalle: str = "") -> Resultado:
            res.codigo = codigo
            res.mensaje = CODIGOS[codigo] + (f": {detalle}" if detalle else "")
            res.fin = dt.datetime.now().isoformat(timespec="seconds")
            apuntar(f"=== Fin (código {codigo}) {res.mensaje} ===")
            historial.anadir(res.como_dict())
            _limpiar_logs(cfg.log_retention_days)
            avanzar("Terminado")
            return res

        apuntar(f"=== Inicio ({origen}) ===")
        avanzar()

        faltan = cfg.faltan()
        if faltan:
            return terminar(4, "falta configurar " + ", ".join(faltan))
        musica = Path(cfg.music_dir)
        if not musica.is_dir():
            return terminar(4, f"no existe la carpeta de música {musica}")

        # Si Syncthing aún está bajando la biblioteca (PC recién migrado),
        # descargar ahora crearía copias distintas de las mismas canciones.
        st = carpeta = None
        if cfg.syncthing_enabled:
            try:
                st = syncthing.Syncthing.descubrir()
                if st and st.vivo():
                    carpeta = st.carpeta_para(cfg.music_dir, cfg.syncthing_folder_id)
                    if carpeta:
                        pendientes = st.pendiente_local(carpeta["id"])
                        if pendientes > 0:
                            return terminar(4, f"Syncthing aún está recibiendo {pendientes} ficheros "
                                               "en la carpeta de música; espero para no duplicar canciones")
                    else:
                        apuntar("AVISO: la carpeta de música no está en Syncthing.")
                else:
                    apuntar("AVISO: Syncthing no responde; sincronizo igualmente.")
            except syncthing.ErrorSyncthing as e:
                apuntar(f"AVISO: {e}")

        if cfg.update_ytdlp:
            avanzar("Actualizando yt-dlp")
            apuntar("Actualizando yt-dlp...")
            rc = _ejecutar([py, "-m", "pip", "install", "--upgrade", "--quiet",
                            "--disable-pip-version-check", "yt-dlp[default]"], log)
            if rc != 0:
                apuntar(f"AVISO: pip falló (código {rc}); sigo con la versión instalada.")
        res.yt_dlp = version_ytdlp()
        apuntar(f"yt-dlp {res.yt_dlp}")

        fichero = Path(cfg.sync_file)
        args = [py, "-m", "spotdl", "sync"]
        if fichero.is_file():
            args.append(str(fichero))
        else:
            fichero.parent.mkdir(parents=True, exist_ok=True)
            args += [cfg.playlist_url, "--save-file", str(fichero)]
            apuntar(f"Primera vez: creo el fichero de sincronización {fichero}")
        args += ["--sync-without-deleting", "--simple-tui", "--save-errors", str(ruta_errores),
                 "--output", str(musica / cfg.filename_template)]

        avanzar("Sincronizando playlist")
        apuntar("Sincronizando playlist...")
        lineas: list[str] = []

        def por_linea(linea: str) -> None:
            lineas.append(linea)
            if m := _RE_DESCARGADA.match(linea):
                res.nuevas.append(m.group(1))
                prog.nuevas = len(res.nuevas)
                avanzar()
            elif m := _RE_PROGRESO.match(linea):
                prog.hechas, prog.total = int(m.group(1)), int(m.group(2))
                avanzar()
            elif m := _RE_ENCONTRADAS.match(linea):
                res.total = prog.total = int(m.group(1))
                avanzar()
            if al_linea:
                al_linea(linea)

        try:
            rc = _ejecutar(args, log, por_linea, cwd=fichero.parent)
        except OSError as e:
            apuntar(f"No se pudo lanzar spotDL: {e}")
            rc = 1
        apuntar(f"spotdl terminó con código {rc}")

        res.fallos = leer_fallos(ruta_errores, lineas)
        apuntar(f"Canciones nuevas: {len(res.nuevas)}")
        apuntar(f"Canciones con error: {len(res.fallos)}")
        for f in res.fallos:
            apuntar(f"  {f['linea']}")

        if res.nuevas and st and carpeta:
            try:
                st.escanear(carpeta["id"])
                apuntar(f"Syncthing: escaneo pedido en «{carpeta['label']}».")
            except syncthing.ErrorSyncthing as e:
                apuntar(f"AVISO: no pude pedir el escaneo a Syncthing: {e}")

        return terminar(clasificar(res.fallos, rc, cfg.max_lookup_errors))
