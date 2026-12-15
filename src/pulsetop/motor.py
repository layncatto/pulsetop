"""Lanza sincronizaciones en segundo plano y las programa a diario.

Lo comparten la bandeja y el panel web. El horario recupera las que se
perdieron con el PC apagado: si a la hora fijada no estaba encendido,
sincroniza en cuanto arranca.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from typing import Callable

from . import config, historial, sync

REINTENTO = dt.timedelta(minutes=30)
ESPERA_INICIAL = 90  # segundos tras arrancar, para que haya red

log = logging.getLogger("pulsetop")


def proxima(cfg: config.Config, ahora: dt.datetime | None = None,
            ejecuciones: list[dict] | None = None) -> dt.datetime:
    """Cuándo toca la siguiente sincronización programada."""
    ahora = ahora or dt.datetime.now()
    ejecuciones = historial.cargar() if ejecuciones is None else ejecuciones
    h, m = cfg.hora()
    hoy = ahora.replace(hour=h, minute=m, second=0, microsecond=0)
    objetivo = hoy if ahora >= hoy else hoy - dt.timedelta(days=1)

    hechas = [e for e in ejecuciones if dt.datetime.fromisoformat(e["inicio"]) >= objetivo]
    codigos = [e.get("codigo") for e in hechas]
    if any(c in sync.CODIGOS_DEFINITIVOS for c in codigos) or codigos.count(2) >= sync.INTENTOS_YOUTUBE:
        return objetivo + dt.timedelta(days=1)
    if hechas:  # sin red, con Syncthing ocupado o con YouTube rechazando: reintenta
        return dt.datetime.fromisoformat(hechas[0]["inicio"]) + REINTENTO
    return objetivo  # pendiente (puede ser ya)


class Motor:
    def __init__(self) -> None:
        self.progreso = sync.Progreso()
        self.ultimo: sync.Resultado | None = None
        self.al_terminar: list[Callable[[sync.Resultado | None, str], None]] = []
        self.al_avanzar: list[Callable[[sync.Progreso], None]] = []
        self._hilo: threading.Thread | None = None
        self._cerrojo = threading.Lock()
        self._parar = threading.Event()

    def en_marcha(self) -> bool:
        return bool(self._hilo and self._hilo.is_alive())

    def ocupado(self) -> bool:
        """En marcha aquí o en otro proceso (por ejemplo `pulsetop sincronizar`)."""
        return self.en_marcha() or sync.hay_otra_en_marcha()

    def lanzar(self, origen: str = "manual") -> bool:
        with self._cerrojo:
            if self.en_marcha():
                return False
            self.progreso = sync.Progreso(fase="Empezando")
            self._hilo = threading.Thread(target=self._correr, args=(origen,), daemon=True,
                                          name="pulsetop-sync")
            self._hilo.start()
            return True

    def _avance(self, prog: sync.Progreso) -> None:
        self.progreso = prog
        for f in self.al_avanzar:
            try:
                f(prog)
            except Exception:
                log.exception("al_avanzar")

    def _correr(self, origen: str) -> None:
        res, error = None, ""
        try:
            res = sync.sincronizar(config.cargar(), origen, self._avance)
        except sync.YaEnMarcha as e:
            error = str(e)
        except Exception as e:  # que un fallo raro no tire la bandeja
            log.exception("sincronización")
            error = f"Error inesperado: {e}"
        self.ultimo = res
        for f in self.al_terminar:
            try:
                f(res, error)
            except Exception:
                log.exception("al_terminar")

    # ── Programación diaria ─────────────────────────────────────────────

    def programar(self) -> None:
        threading.Thread(target=self._bucle, daemon=True, name="pulsetop-horario").start()

    def parar(self) -> None:
        self._parar.set()

    def _bucle(self) -> None:
        if self._parar.wait(ESPERA_INICIAL):
            return
        while not self._parar.is_set():
            try:
                cfg = config.cargar()
                if not cfg.faltan() and dt.datetime.now() >= proxima(cfg) and not self.ocupado():
                    self.lanzar("programado")
            except Exception:
                log.exception("horario")
            self._parar.wait(60)
