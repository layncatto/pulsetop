"""Icono de la bandeja: sincroniza a su hora, avisa de lo nuevo y de los fallos."""

from __future__ import annotations

import logging
import logging.handlers
import os
import webbrowser

from PIL import Image, ImageDraw

from . import APP_NAME, config, historial, motor, panel, paths, sync

COLORES = {
    "ok": (225, 29, 72),       # rojo corazón
    "ocupado": (59, 130, 246),  # azul mientras sincroniza
    "error": (245, 158, 11),    # ámbar si la última falló
    "neutro": (148, 163, 184),  # gris: aún no ha sincronizado
}


def icono(estado: str) -> Image.Image:
    """Corazón dibujado a 4x y reducido (bordes suaves)."""
    escala, lado = 4, 64
    img = Image.new("RGBA", (lado * escala, lado * escala), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    color = COLORES.get(estado, COLORES["neutro"])
    s = escala
    r = 15 * s
    d.ellipse((4 * s, 8 * s, 4 * s + 2 * r, 8 * s + 2 * r), fill=color)
    d.ellipse((30 * s, 8 * s, 30 * s + 2 * r, 8 * s + 2 * r), fill=color)
    d.polygon([(5 * s, 28 * s), (59 * s, 28 * s), (32 * s, 58 * s)], fill=color)
    if estado == "error":
        d.rectangle((29 * s, 16 * s, 35 * s, 36 * s), fill="white")
        d.rectangle((29 * s, 40 * s, 35 * s, 46 * s), fill="white")
    return img.resize((lado, lado), Image.LANCZOS)


def _estado_por_historial() -> str:
    ultima = historial.ultima()
    if not ultima:
        return "neutro"
    return "ok" if ultima.get("codigo") in (0,) else "error"


def _texto(ultima: dict | None) -> str:
    if not ultima:
        return f"{APP_NAME}: aún no ha sincronizado"
    hora = ultima["inicio"][11:16]
    fecha = ultima["inicio"][:10]
    nuevas = len(ultima.get("nuevas", []))
    return f"{APP_NAME} · {fecha} {hora} · {sync.CODIGOS.get(ultima['codigo'], '?')} · {nuevas} nuevas"[:127]


def _configurar_log() -> None:
    manejador = logging.handlers.RotatingFileHandler(paths.data_dir() / "pulsetop.log",
                                                     maxBytes=512_000, backupCount=2, encoding="utf-8")
    manejador.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    raiz = logging.getLogger("pulsetop")
    raiz.addHandler(manejador)
    raiz.setLevel(logging.INFO)


def main() -> None:
    import pystray  # import tardío: la CLI no lo necesita

    _configurar_log()
    cfg = config.cargar()
    if panel.ya_hay_otro(cfg.panel_port):
        webbrowser.open(panel.url(cfg))  # ya hay una bandeja: solo abrimos su panel
        return

    m = motor.Motor()
    try:
        panel.arrancar(m, cfg.panel_port)
    except OSError as e:
        logging.getLogger("pulsetop").error("No pude abrir el panel en el puerto %s: %s", cfg.panel_port, e)

    def abrir_panel(*_):
        webbrowser.open(panel.url(config.cargar()))

    def sincronizar(*_):
        if m.ocupado():
            icon.notify("Ya hay una sincronización en marcha.", APP_NAME)
        else:
            m.lanzar("bandeja")

    def abrir_musica(*_):
        carpeta = config.cargar().music_dir
        if carpeta and os.path.isdir(carpeta):
            os.startfile(carpeta)

    def abrir_log(*_):
        ultima = historial.ultima()
        if ultima:
            ruta = paths.logs_dir() / ultima["log"]
            if ruta.is_file():
                os.startfile(ruta)

    def salir(*_):
        m.parar()
        icon.stop()

    icon = pystray.Icon(
        "pulsetop", icono(_estado_por_historial()), _texto(historial.ultima()),
        menu=pystray.Menu(
            pystray.MenuItem("Sincronizar ahora", sincronizar, enabled=lambda _: not m.en_marcha()),
            pystray.MenuItem("Abrir panel", abrir_panel, default=True),
            pystray.MenuItem("Abrir carpeta de música", abrir_musica),
            pystray.MenuItem("Ver último log", abrir_log),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Salir", salir),
        ),
    )

    def al_avanzar(prog: sync.Progreso) -> None:
        icon.icon = icono("ocupado")
        extra = f" {prog.hechas}/{prog.total}" if prog.total else ""
        icon.title = f"{APP_NAME}: {prog.fase}{extra}"[:127]

    def al_terminar(res: sync.Resultado | None, error: str) -> None:
        icon.icon = icono(_estado_por_historial())
        icon.title = _texto(historial.ultima())
        if res is None:
            icon.notify(error or "No se pudo sincronizar.", APP_NAME)
            return
        if res.codigo == 0 and res.nuevas:
            lista = "\n".join(res.nuevas[:4]) + (f"\n… y {len(res.nuevas) - 4} más" if len(res.nuevas) > 4 else "")
            icon.notify(lista, f"♥ {len(res.nuevas)} canciones nuevas")
        elif res.codigo == 0:
            if config.cargar().notify_when_nothing_new:
                icon.notify("Todo al día, nada nuevo.", APP_NAME)
        else:
            icon.notify(res.mensaje[:200], f"{APP_NAME}: revisa la sincronización")

    m.al_avanzar.append(al_avanzar)
    m.al_terminar.append(al_terminar)
    m.programar()
    icon.run()
