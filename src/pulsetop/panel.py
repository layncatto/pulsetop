"""Panel web local (solo 127.0.0.1) con estado, historial, ajustes y diagnóstico.

Seguridad: escucha solo en 127.0.0.1, comprueba la cabecera Host (contra
DNS rebinding) y toda la API exige un token que solo conoce la propia página.
Una web cualquiera no puede leer el token ni mandar la cabecera sin CORS.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import re
import threading
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlparse

from . import __version__, config, diagnostico, historial, motor, paths, spicetify, syncthing

log = logging.getLogger("pulsetop")
_RE_LOG = re.compile(r"^(sync|errores)_[\d_-]+\.(log|txt)$")


def url(cfg: config.Config) -> str:
    return f"http://127.0.0.1:{cfg.panel_port}/"


def ya_hay_otro(puerto: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/api/ping", timeout=1.5) as r:
            return json.loads(r.read()).get("app") == "pulsetop"
    except (OSError, ValueError):
        return False


class _Servidor(ThreadingHTTPServer):
    daemon_threads = True
    # En Windows SO_REUSEADDR deja a dos procesos escuchar en el mismo puerto.
    allow_reuse_address = False

    def __init__(self, puerto: int, motor_: motor.Motor):
        self.motor = motor_
        self.puerto = puerto
        super().__init__(("127.0.0.1", puerto), _Manejador)


class _Manejador(BaseHTTPRequestHandler):
    server: _Servidor
    server_version = "PulseTop"

    def log_message(self, formato, *args):  # silencio en consola
        log.debug("panel: " + formato, *args)

    # ── utilidades ──────────────────────────────────────────────────────

    def _host_valido(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        return host in (f"127.0.0.1:{self.server.puerto}", f"localhost:{self.server.puerto}")

    def _token_valido(self, cfg: config.Config) -> bool:
        return hmac.compare_digest(self.headers.get("X-PulseTop-Token", ""), cfg.panel_token)

    def _enviar(self, estado: int, cuerpo: bytes, tipo: str) -> None:
        self.send_response(estado)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _json(self, datos, estado: int = 200) -> None:
        self._enviar(estado, json.dumps(datos, ensure_ascii=False).encode("utf-8"),
                     "application/json; charset=utf-8")

    def _error(self, estado: int, texto: str) -> None:
        self._json({"error": texto}, estado)

    def _cuerpo(self) -> dict:
        largo = int(self.headers.get("Content-Length") or 0)
        if largo > 64_000:
            raise ValueError("Petición demasiado grande")
        crudo = self.rfile.read(largo) if largo else b"{}"
        datos = json.loads(crudo or b"{}")
        if not isinstance(datos, dict):
            raise ValueError("Se esperaba un objeto JSON")
        return datos

    def _preparar(self) -> config.Config | None:
        if not self._host_valido():
            self._error(HTTPStatus.FORBIDDEN, "Host no permitido")
            return None
        return config.cargar()

    # ── GET ─────────────────────────────────────────────────────────────

    def do_GET(self):
        cfg = self._preparar()
        if cfg is None:
            return
        ruta = urlparse(self.path)
        if ruta.path == "/":
            html = resources.files("pulsetop").joinpath("web", "panel.html").read_text(encoding="utf-8")
            html = html.replace("__TOKEN__", cfg.panel_token).replace("__VERSION__", __version__)
            self._enviar(200, html.encode("utf-8"), "text/html; charset=utf-8")
            return
        if ruta.path == "/api/ping":
            self._json({"app": "pulsetop", "version": __version__})
            return
        if not self._token_valido(cfg):
            self._error(HTTPStatus.UNAUTHORIZED, "Token incorrecto")
            return
        try:
            if ruta.path == "/api/estado":
                self._json(self._estado(cfg))
            elif ruta.path == "/api/movil":
                self._json(syncthing.resumen(cfg.music_dir, cfg.syncthing_folder_id) if cfg.music_dir
                           else {"instalado": False, "detalle": "Falta la carpeta de música"})
            elif ruta.path == "/api/config":
                self._json(cfg.publica())
            elif ruta.path == "/api/diagnostico":
                self._json([c.como_dict() for c in diagnostico.diagnosticar(cfg)])
            elif ruta.path == "/api/log":
                nombre = (parse_qs(ruta.query).get("nombre") or [""])[0]
                fichero = paths.logs_dir() / nombre
                if not _RE_LOG.match(nombre) or not fichero.is_file():
                    self._error(HTTPStatus.NOT_FOUND, "No existe ese log")
                    return
                self._enviar(200, fichero.read_bytes(), "text/plain; charset=utf-8")
            else:
                self._error(HTTPStatus.NOT_FOUND, "No existe")
        except Exception as e:
            log.exception("panel GET")
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, str(e))

    def _estado(self, cfg: config.Config) -> dict:
        m = self.server.motor
        ejecuciones = historial.cargar()
        try:
            siguiente = motor.proxima(cfg, ejecuciones=ejecuciones).isoformat(timespec="minutes")
        except ValueError:
            siguiente = None
        return {
            "version": __version__,
            "en_marcha": m.ocupado(),
            "progreso": vars(m.progreso),
            "proxima": siguiente,
            "faltan": cfg.faltan(),
            "musica": cfg.music_dir,
            "historial": ejecuciones[:30],
        }

    # ── POST ────────────────────────────────────────────────────────────

    def do_POST(self):
        cfg = self._preparar()
        if cfg is None:
            return
        if not self._token_valido(cfg):
            self._error(HTTPStatus.UNAUTHORIZED, "Token incorrecto")
            return
        ruta = urlparse(self.path).path
        try:
            cuerpo = self._cuerpo()
            if ruta == "/api/sincronizar":
                if self.server.motor.ocupado():
                    self._error(HTTPStatus.CONFLICT, "Ya hay una sincronización en marcha")
                else:
                    self.server.motor.lanzar("panel")
                    self._json({"ok": True})
            elif ruta == "/api/config":
                config.aplicar_cambios(cfg, cuerpo)
                config.guardar(cfg)
                self._json(cfg.publica())
            elif ruta == "/api/spicetify":
                hecho = spicetify.instalar(cfg.playlist_id or "", cfg.spicetify_full_sync,
                                           aplicar=bool(cuerpo.get("aplicar")))
                self._json({"ok": True, "detalle": hecho})
            elif ruta == "/api/escanear":
                st = syncthing.Syncthing.descubrir()
                carpeta = st.carpeta_para(cfg.music_dir, cfg.syncthing_folder_id) if st else None
                if not carpeta:
                    self._error(HTTPStatus.NOT_FOUND, "La carpeta de música no está en Syncthing")
                    return
                st.escanear(carpeta["id"])
                self._json({"ok": True})
            elif ruta == "/api/abrir-musica":
                if os.name == "nt" and cfg.music_dir and os.path.isdir(cfg.music_dir):
                    os.startfile(cfg.music_dir)  # noqa: S606 (ruta de la propia config)
                self._json({"ok": True})
            else:
                self._error(HTTPStatus.NOT_FOUND, "No existe")
        except (ValueError, FileNotFoundError, syncthing.ErrorSyncthing) as e:
            self._error(HTTPStatus.BAD_REQUEST, str(e))
        except Exception as e:
            log.exception("panel POST")
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, str(e))


def arrancar(motor_: motor.Motor, puerto: int) -> _Servidor:
    servidor = _Servidor(puerto, motor_)
    threading.Thread(target=servidor.serve_forever, daemon=True, name="pulsetop-panel").start()
    return servidor
