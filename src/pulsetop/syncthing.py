"""Cliente mínimo de la API REST del Syncthing que ya tienes instalado.

PulseTop no trae su propio Syncthing: lee la API key del config.xml local y
habla con la instancia que ya corre, sin tocar tus otras carpetas.
"""

from __future__ import annotations

import json
import os
import random
import ssl
import string
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

WINGET_ID = "BillStewart.SyncthingWindowsSetup"


class ErrorSyncthing(RuntimeError):
    pass


def _candidatos() -> list[Path]:
    rutas = []
    if os.environ.get("STHOMEDIR"):
        rutas.append(Path(os.environ["STHOMEDIR"]) / "config.xml")
    if os.name == "nt":
        for var in ("LOCALAPPDATA", "APPDATA"):
            if os.environ.get(var):
                rutas.append(Path(os.environ[var]) / "Syncthing" / "config.xml")
    else:
        casa = Path.home()
        rutas += [
            casa / ".local" / "state" / "syncthing" / "config.xml",
            casa / ".config" / "syncthing" / "config.xml",
            casa / "Library" / "Application Support" / "Syncthing" / "config.xml",
        ]
    return rutas


def config_xml() -> Path | None:
    return next((p for p in _candidatos() if p.is_file()), None)


def _misma_ruta(a: str, b: str) -> bool:
    def norm(p: str) -> str:
        return os.path.normcase(os.path.normpath(os.path.expanduser(p.strip())))

    return bool(a and b) and norm(a) == norm(b)


def _id_carpeta() -> str:
    letras = string.ascii_lowercase + string.digits
    return "-".join("".join(random.choices(letras, k=5)) for _ in range(2))


class Syncthing:
    def __init__(self, base: str, apikey: str, ruta_config: Path | None = None,
                 carpetas: list[dict] | None = None, dispositivos: dict[str, str] | None = None):
        self.base = base.rstrip("/")
        self.apikey = apikey
        self.ruta_config = ruta_config
        self._carpetas_xml = carpetas or []
        self._dispositivos_xml = dispositivos or {}

    # ── Descubrimiento ──────────────────────────────────────────────────

    @classmethod
    def descubrir(cls) -> "Syncthing | None":
        ruta = config_xml()
        return cls.desde_config(ruta) if ruta else None

    @classmethod
    def desde_config(cls, ruta: Path) -> "Syncthing":
        raiz = ET.parse(ruta).getroot()
        gui = raiz.find("gui")
        if gui is None:
            raise ErrorSyncthing("config.xml sin sección <gui>")
        tls = (gui.get("tls") or "").lower() == "true"
        direccion = (gui.findtext("address") or "127.0.0.1:8384").strip()
        host, _, puerto = direccion.rpartition(":")
        if host in ("", "0.0.0.0", "[::]", "::"):
            host = "127.0.0.1"
        base = f"{'https' if tls else 'http'}://{host}:{puerto}"
        carpetas = [
            {
                "id": f.get("id"),
                "label": f.get("label") or f.get("id"),
                "path": f.get("path"),
                "devices": [d.get("id") for d in f.findall("device")],
            }
            for f in raiz.findall("folder")
        ]
        dispositivos = {d.get("id"): d.get("name") or d.get("id", "")[:7] for d in raiz.findall("device")}
        return cls(base, (gui.findtext("apikey") or "").strip(), ruta, carpetas, dispositivos)

    # ── HTTP ────────────────────────────────────────────────────────────

    def _pedir(self, metodo: str, ruta: str, params: dict | None = None,
               cuerpo: object | None = None, timeout: float = 5):
        url = self.base + ruta
        if params:
            url += "?" + urllib.parse.urlencode(params)
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        peticion = urllib.request.Request(
            url, data=datos, method=metodo,
            headers={"X-API-Key": self.apikey, "Content-Type": "application/json"},
        )
        # La GUI local con TLS usa un certificado autofirmado.
        contexto = ssl._create_unverified_context() if url.startswith("https") else None
        try:
            with urllib.request.urlopen(peticion, timeout=timeout, context=contexto) as r:
                crudo = r.read()
        except urllib.error.HTTPError as e:
            raise ErrorSyncthing(f"{metodo} {ruta}: HTTP {e.code}") from e
        except (urllib.error.URLError, OSError) as e:
            raise ErrorSyncthing(f"No se puede hablar con Syncthing en {self.base}: {e}") from e
        return json.loads(crudo) if crudo.strip() else None

    # ── Consultas ───────────────────────────────────────────────────────

    def vivo(self) -> bool:
        try:
            return (self._pedir("GET", "/rest/system/ping", timeout=2) or {}).get("ping") == "pong"
        except ErrorSyncthing:
            return False

    def mi_id(self) -> str:
        return self._pedir("GET", "/rest/system/status")["myID"]

    def carpetas(self) -> list[dict]:
        crudas = self._pedir("GET", "/rest/config/folders") or []
        return [
            {
                "id": c["id"],
                "label": c.get("label") or c["id"],
                "path": c.get("path", ""),
                "devices": [d["deviceID"] for d in c.get("devices", [])],
            }
            for c in crudas
        ]

    def dispositivos(self) -> dict[str, str]:
        crudos = self._pedir("GET", "/rest/config/devices") or []
        return {d["deviceID"]: d.get("name") or d["deviceID"][:7] for d in crudos}

    def carpeta_para(self, ruta: str, id_preferido: str = "") -> dict | None:
        lista = self.carpetas()
        if id_preferido:
            return next((c for c in lista if c["id"] == id_preferido), None)
        return next((c for c in lista if _misma_ruta(c["path"], ruta)), None)

    def estado_carpeta(self, id_carpeta: str) -> dict:
        return self._pedir("GET", "/rest/db/status", {"folder": id_carpeta}) or {}

    def pendiente_local(self, id_carpeta: str) -> int:
        """Ficheros que este equipo aún tiene que recibir de otros dispositivos."""
        estado = self.estado_carpeta(id_carpeta)
        return int(estado.get("needFiles", 0) or 0)

    def completado(self, id_carpeta: str, dispositivo: str) -> dict:
        return self._pedir("GET", "/rest/db/completion", {"folder": id_carpeta, "device": dispositivo}) or {}

    def conectados(self) -> dict[str, bool]:
        datos = self._pedir("GET", "/rest/system/connections") or {}
        return {k: bool(v.get("connected")) for k, v in (datos.get("connections") or {}).items()}

    # ── Acciones ────────────────────────────────────────────────────────

    def escanear(self, id_carpeta: str) -> None:
        self._pedir("POST", "/rest/db/scan", {"folder": id_carpeta})

    def compartir(self, ruta: str, etiqueta: str, dispositivos: list[str]) -> str:
        """Añade la carpeta a Syncthing y la comparte con esos dispositivos."""
        plantilla = self._pedir("GET", "/rest/config/defaults/folder") or {}
        yo = self.mi_id()
        carpeta = dict(plantilla)
        carpeta.update({
            "id": _id_carpeta(),
            "label": etiqueta,
            "path": ruta,
            "type": "sendreceive",
            "devices": [{"deviceID": d} for d in dict.fromkeys([yo, *dispositivos])],
        })
        self._pedir("POST", "/rest/config/folders", cuerpo=carpeta)
        return carpeta["id"]

    # ── Resumen para el panel ───────────────────────────────────────────

    def resumen(self, ruta: str, id_preferido: str = "") -> dict:
        info: dict = {"instalado": True, "vivo": False, "carpeta": None, "dispositivos": []}
        if not self.vivo():
            info["detalle"] = "Syncthing está instalado pero no responde (¿no está arrancado?)."
            return info
        info["vivo"] = True
        carpeta = self.carpeta_para(ruta, id_preferido)
        if not carpeta:
            info["detalle"] = "La carpeta de música no está en Syncthing."
            return info
        estado = self.estado_carpeta(carpeta["id"])
        info["carpeta"] = {"id": carpeta["id"], "label": carpeta["label"], "estado": estado.get("state", "")}
        yo = self.mi_id()
        nombres = self.dispositivos()
        conexiones = self.conectados()
        for disp in carpeta["devices"]:
            if disp == yo:
                continue
            fila = {"id": disp[:7], "nombre": nombres.get(disp, disp[:7]),
                    "conectado": conexiones.get(disp, False), "completado": None, "pendientes": None}
            try:
                comp = self.completado(carpeta["id"], disp)
                fila["completado"] = round(float(comp.get("completion", 0)), 1)
                fila["pendientes"] = int(comp.get("needItems", 0) or 0)
            except ErrorSyncthing:
                pass
            info["dispositivos"].append(fila)
        return info


def resumen(ruta: str, id_preferido: str = "") -> dict:
    st = Syncthing.descubrir()
    if st is None:
        return {"instalado": False, "vivo": False, "carpeta": None, "dispositivos": [],
                "detalle": "No encuentro Syncthing en este equipo."}
    try:
        return st.resumen(ruta, id_preferido)
    except ErrorSyncthing as e:
        return {"instalado": True, "vivo": False, "carpeta": None, "dispositivos": [], "detalle": str(e)}
