"""Historial de sincronizaciones (las últimas N), en un JSON pequeño."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from . import paths

MAXIMO = 100
_cerrojo = threading.Lock()


def cargar() -> list[dict]:
    ruta = paths.state_file()
    if not ruta.exists():
        return []
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return datos.get("ejecuciones", []) if isinstance(datos, dict) else []


def anadir(ejecucion: dict) -> None:
    with _cerrojo:
        lista = [ejecucion, *cargar()][:MAXIMO]
        ruta = paths.state_file()
        fd, tmp = tempfile.mkstemp(dir=ruta.parent, prefix=".historial-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"ejecuciones": lista}, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, ruta)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise


def ultima() -> dict | None:
    lista = cargar()
    return lista[0] if lista else None
