"""Línea de comandos de PulseTop. Sin argumentos muestra el estado."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

from . import APP_NAME, __version__, arranque, config, diagnostico, historial, motor, paths, spicetify, sync, syncthing

ICONOS = {"ok": "✓", "aviso": "!", "mal": "✗"}


def _utf8() -> None:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


# ── Preguntas del asistente ─────────────────────────────────────────────────

class _Asistente:
    def __init__(self, sin_preguntas: bool):
        self.sin_preguntas = sin_preguntas or not sys.stdin.isatty()

    def texto(self, pregunta: str, defecto: str = "") -> str:
        if self.sin_preguntas:
            return defecto
        sufijo = f" [{defecto}]" if defecto else ""
        respuesta = input(f"{pregunta}{sufijo}: ").strip().strip('"')
        return respuesta or defecto

    def si(self, pregunta: str, defecto: bool = True) -> bool:
        if self.sin_preguntas:
            return defecto
        opciones = "S/n" if defecto else "s/N"
        respuesta = input(f"{pregunta} ({opciones}): ").strip().lower()
        return defecto if not respuesta else respuesta in ("s", "si", "sí", "y", "yes")


def _winget(paquete: str) -> bool:
    if not shutil.which("winget"):
        print(f"  No tengo winget. Instala {paquete} a mano.")
        return False
    r = subprocess.run(["winget", "install", "--id", paquete, "-e"])
    return r.returncode == 0


def _playlist_detectada(cfg: config.Config) -> str:
    if cfg.playlist_url:
        return cfg.playlist_url
    pid = spicetify.id_instalado()
    if pid and pid != "PEGA_AQUI_EL_ID":
        return f"https://open.spotify.com/playlist/{pid}"
    fichero = Path(cfg.sync_file)
    if fichero.is_file():
        try:
            for q in json.loads(fichero.read_text(encoding="utf-8")).get("query", []):
                if config.id_de_playlist(q):
                    return q
        except (OSError, ValueError):
            pass
    return ""


def configurar(sin_preguntas: bool = False) -> int:
    a = _Asistente(sin_preguntas)
    cfg = config.cargar()
    print(f"{APP_NAME} {__version__} · configuración\n")

    # 1. Playlist
    print("1) Playlist de Spotify que recibe tus ❤ (la que rellena mirror-likes.js).")
    print("   Tiene que ser una playlist normal tuya; spotDL la lee sin iniciar sesión.")
    while True:
        url = a.texto("   Enlace de la playlist", _playlist_detectada(cfg))
        if config.id_de_playlist(url) or (not url and a.sin_preguntas):
            break
        print("   Eso no parece un enlace de playlist de Spotify.")

    # 2. Fichero .spotdl
    print("\n2) Fichero .spotdl: el registro de lo que ya está descargado.")
    print("   Si ya usabas spotdl sync, indica tu fichero; si no, Enter y se crea uno nuevo.")
    sync_file = a.texto("   Ruta del .spotdl", cfg.sync_file)

    # 3. Carpeta de música
    print("\n3) Carpeta de música: donde caen las canciones y la que Syncthing lleva al móvil.")
    st = syncthing.Syncthing.descubrir()
    vivo = bool(st and st.vivo())
    defecto = cfg.music_dir
    if vivo and not defecto:
        carpetas = st.carpetas()
        for i, c in enumerate(carpetas, 1):
            print(f"   {i}. {c['label']}  ({c['path']})")
        eleccion = a.texto("   Número de la carpeta de Syncthing, o una ruta", "")
        if eleccion.isdigit() and 1 <= int(eleccion) <= len(carpetas):
            defecto = carpetas[int(eleccion) - 1]["path"]
        else:
            defecto = eleccion
    music_dir = a.texto("   Carpeta de música", defecto)
    if music_dir and not Path(music_dir).is_dir() and a.si(f"   {music_dir} no existe. ¿La creo?"):
        Path(music_dir).mkdir(parents=True, exist_ok=True)

    # 4. Hora
    print("\n4) Hora de la sincronización diaria (si el PC está apagado, se hace al encenderlo).")
    while True:
        hora = a.texto("   Hora", cfg.daily_time)
        try:
            config.validar_hora(hora)
            break
        except ValueError as e:
            print(f"   {e}")

    config.aplicar_cambios(cfg, {"playlist_url": url, "sync_file": sync_file,
                                 "music_dir": music_dir, "daily_time": hora})
    config.guardar(cfg)
    print(f"\n   Guardado en {paths.config_file()}")

    # 5. ffmpeg y deno
    print("\n5) Herramientas de spotDL (ffmpeg convierte el audio; deno lo exige YouTube):")
    diagnostico.descargar_binarios()

    # 6. Spicetify
    if cfg.spicetify_enabled:
        print("\n6) Spicetify + mirror-likes.js (copia tus ❤ a la playlist).")
        if not spicetify.ejecutable():
            print("   Spicetify no está instalado. Necesita el Spotify de escritorio de spotify.com"
                  " (el de Microsoft Store no vale).")
            if a.si("   ¿Lo instalo con winget?"):
                _winget(spicetify.WINGET_ID)
        if spicetify.ejecutable() and cfg.playlist_id:
            try:
                aplicar = a.si("   ¿Instalo la extensión y aplico Spicetify ahora? (reinicia Spotify)")
                for linea in spicetify.instalar(cfg.playlist_id, cfg.spicetify_full_sync, aplicar=aplicar):
                    print(f"   {linea}")
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                print(f"   No pude instalar la extensión: {e}")

    # 7. Syncthing
    if cfg.syncthing_enabled:
        print("\n7) Syncthing (lleva la carpeta al móvil).")
        if st is None:
            print("   Syncthing no está instalado.")
            if a.si("   ¿Lo instalo con winget? (Syncthing Windows Setup: arranca solo al iniciar sesión)"):
                _winget(syncthing.WINGET_ID)
                print("   Ábrelo, empareja el móvil y vuelve a ejecutar «pulsetop configurar».")
        elif not vivo:
            print("   Syncthing está instalado pero no responde. Arráncalo y repite este paso.")
        elif music_dir:
            carpeta = st.carpeta_para(music_dir)
            if carpeta:
                print(f"   La carpeta ya está en Syncthing como «{carpeta['label']}».")
            else:
                dispositivos = {k: v for k, v in st.dispositivos().items() if k != st.mi_id()}
                if not dispositivos:
                    print("   No hay dispositivos emparejados. Empareja el móvil en la web de Syncthing.")
                elif a.si("   La carpeta no está en Syncthing. ¿La añado y la comparto?"):
                    elegidos = [d for d, nombre in dispositivos.items()
                                if a.si(f"     ¿Compartir con «{nombre}»?")]
                    nuevo = st.compartir(music_dir, Path(music_dir).name, elegidos)
                    print(f"   Añadida con ID {nuevo}. Acepta la carpeta en el móvil.")

    # 8. Arranque
    if os.name == "nt":
        print("\n8) Arranque con Windows.")
        if a.si("   ¿Arranco PulseTop en la bandeja al iniciar sesión?", True):
            try:
                print(f"   Acceso directo en {arranque.activar()}")
            except (OSError, subprocess.SubprocessError) as e:
                print(f"   No pude crear el acceso directo: {e}")

    print("\nDiagnóstico:")
    return mostrar_diagnostico(cfg)


def mostrar_diagnostico(cfg: config.Config | None = None) -> int:
    cfg = cfg or config.cargar()
    peor = 0
    for c in diagnostico.diagnosticar(cfg):
        print(f"  {ICONOS[c.estado]} {c.nombre:<22} {c.detalle}")
        if c.arreglo and c.estado != "ok":
            print(f"    → {c.arreglo}")
        peor = max(peor, {"ok": 0, "aviso": 0, "mal": 1}[c.estado])
    return peor


def mostrar_estado() -> int:
    cfg = config.cargar()
    print(f"{APP_NAME} {__version__}")
    ultima = historial.ultima()
    if ultima:
        print(f"  Última:  {ultima['inicio'].replace('T', ' ')} · {sync.CODIGOS.get(ultima['codigo'], '?')}"
              f" · {len(ultima['nuevas'])} nuevas · {len(ultima['fallos'])} errores")
    else:
        print("  Aún no ha sincronizado.")
    if not cfg.faltan():
        print(f"  Próxima: {motor.proxima(cfg):%Y-%m-%d %H:%M}")
    else:
        print("  Falta configurar: " + ", ".join(cfg.faltan()) + " → pulsetop configurar")
    print(f"  Panel:   {'abierto en ' + _url(cfg) if _panel_vivo(cfg) else 'cerrado (pulsetop bandeja)'}")
    print(f"  Config:  {paths.config_file()}")
    print(f"  Logs:    {paths.logs_dir()}")
    return 0


def _url(cfg):
    from . import panel
    return panel.url(cfg)


def _panel_vivo(cfg) -> bool:
    from . import panel
    return panel.ya_hay_otro(cfg.panel_port)


def sincronizar(silencioso: bool = False) -> int:
    cfg = config.cargar()

    def eco(linea: str) -> None:
        if not silencioso and not linea.endswith(" complete"):
            print(linea)

    try:
        res = sync.sincronizar(cfg, "cli", al_linea=eco)
    except sync.YaEnMarcha as e:
        print(e)
        return 4
    print()
    print(f"Resultado: {res.codigo} = {res.mensaje}")
    print(f"Nuevas: {len(res.nuevas)} · Errores: {len(res.fallos)}")
    for f in res.fallos:
        print(f"  {f['linea']}")
    print(f"Log: {paths.logs_dir() / res.log}")
    return res.codigo


def main(argv: list[str] | None = None) -> int:
    _utf8()
    p = argparse.ArgumentParser(prog="pulsetop", description=f"{APP_NAME}: tus ❤ de Spotify, en el móvil.")
    p.add_argument("--version", action="version", version=f"pulsetop {__version__}")
    sub = p.add_subparsers(dest="orden", metavar="orden")
    sub.add_parser("estado", aliases=["status"], help="última sincronización y próxima")
    s = sub.add_parser("sincronizar", aliases=["sync"], help="sincroniza ahora (en esta consola)")
    s.add_argument("-q", "--silencioso", action="store_true", help="no mostrar la salida de spotDL")
    c = sub.add_parser("configurar", aliases=["setup"], help="asistente de configuración")
    c.add_argument("--sin-preguntas", action="store_true", help="acepta lo detectado")
    sub.add_parser("diagnostico", aliases=["doctor"], help="comprueba todas las piezas")
    sub.add_parser("bandeja", aliases=["tray"], help="icono de la bandeja + panel + horario")
    sub.add_parser("panel", help="abre el panel web")
    sp = sub.add_parser("spicetify", help="(re)instala mirror-likes.js")
    sp.add_argument("--aplicar", action="store_true", help="ejecuta también spicetify apply (reinicia Spotify)")
    ar = sub.add_parser("arranque", help="arrancar con Windows: on | off | estado")
    ar.add_argument("modo", choices=["on", "off", "estado"])
    ex = sub.add_parser("exportar", help="guarda todo en un .zip para otro PC")
    ex.add_argument("zip", type=Path)
    ex.add_argument("--con-syncthing", action="store_true", help="incluye la identidad de Syncthing")
    im = sub.add_parser("importar", help="restaura un .zip de «pulsetop exportar»")
    im.add_argument("zip", type=Path)
    im.add_argument("--musica", help="carpeta de música en este PC (si cambia)")
    im.add_argument("--fichero-sync", help="ruta del .spotdl en este PC (si cambia)")
    im.add_argument("--con-syncthing", action="store_true", help="restaura también la identidad de Syncthing")
    args = p.parse_args(argv)

    orden = args.orden
    if orden in (None, "estado", "status"):
        return mostrar_estado()
    if orden in ("sincronizar", "sync"):
        return sincronizar(args.silencioso)
    if orden in ("configurar", "setup"):
        return configurar(args.sin_preguntas)
    if orden in ("diagnostico", "doctor"):
        return mostrar_diagnostico()
    if orden in ("bandeja", "tray"):
        from . import bandeja
        bandeja.main()
        return 0
    if orden == "panel":
        cfg = config.cargar()
        if _panel_vivo(cfg):
            webbrowser.open(_url(cfg))
        else:
            print("La bandeja no está abierta; la arranco.")
            subprocess.Popen([str(arranque.ejecutable_gui() or "pulsetopw")], close_fds=True)
        return 0
    if orden == "spicetify":
        cfg = config.cargar()
        for linea in spicetify.instalar(cfg.playlist_id or "", cfg.spicetify_full_sync, aplicar=args.aplicar):
            print(linea)
        if not args.aplicar:
            print("Para que Spotify la cargue: pulsetop spicetify --aplicar")
        return 0
    if orden == "arranque":
        if args.modo == "on":
            print(f"Activado: {arranque.activar()}")
        elif args.modo == "off":
            arranque.desactivar()
            print("Desactivado.")
        else:
            print("activado" if arranque.activado() else "desactivado")
        return 0
    if orden == "exportar":
        from . import migracion
        migracion.exportar(args.zip, args.con_syncthing)
        return 0
    if orden == "importar":
        from . import migracion
        cfg = migracion.importar(args.zip, args.musica, args.fichero_sync, args.con_syncthing)
        print("\nRevisa que todo esté en su sitio:")
        return mostrar_diagnostico(cfg)
    p.print_help()
    return 2


def main_gui() -> None:
    """Entrada de pulsetopw.exe (sin consola): la bandeja."""
    from . import bandeja
    bandeja.main()


if __name__ == "__main__":
    sys.exit(main())
