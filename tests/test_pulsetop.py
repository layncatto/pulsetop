"""Pruebas de las piezas puras. Ejecutar con PULSETOP_HOME apuntando a una carpeta temporal."""

import datetime as dt
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="pulsetop-test-")
os.environ["PULSETOP_HOME"] = _TMP

from pulsetop import config, motor, spicetify, sync, syncthing  # noqa: E402


class Fallos(unittest.TestCase):
    def test_lee_errores_y_previos(self):
        errores = Path(_TMP) / "errores.txt"
        errores.write_text(
            "https://open.spotify.com/track/abc - LookupError: No results found for song: X\n"
            "https://open.spotify.com/track/def - AudioProviderError: YT-DLP download error\n",
            encoding="utf-8")
        log = ["Artista - X generated an exception: Could not get song info", "otra línea"]
        fallos = sync.leer_fallos(errores, log)
        self.assertEqual([f["tipo"] for f in fallos], ["LookupError", "AudioProviderError", "ErrorPrevio"])

    def test_clasificar(self):
        f = lambda *tipos: [{"tipo": t, "linea": ""} for t in tipos]  # noqa: E731
        self.assertEqual(sync.clasificar([], 1, 3), 1)
        self.assertEqual(sync.clasificar(f("AudioProviderError"), 0, 3), 2)
        self.assertEqual(sync.clasificar(f("LookupError", "LookupError"), 0, 3), 0)
        self.assertEqual(sync.clasificar(f("LookupError", "ErrorPrevio", "LookupError"), 0, 3), 3)

    def test_fichero_inexistente(self):
        self.assertEqual(sync.leer_fallos(Path(_TMP) / "no.txt", []), [])


class Configuracion(unittest.TestCase):
    def test_id_de_playlist(self):
        self.assertEqual(config.id_de_playlist(
            "https://open.spotify.com/playlist/1a2B3c4D5e6F7g8H9i0JkL?si=xyz"), "1a2B3c4D5e6F7g8H9i0JkL")
        self.assertEqual(config.id_de_playlist("spotify:playlist:1a2B3c4D5e6F7g8H9i0JkL"), "1a2B3c4D5e6F7g8H9i0JkL")
        self.assertIsNone(config.id_de_playlist("https://open.spotify.com/track/1a2B3c4D5e6F7g8H9i0JkL"))

    def test_aplicar_cambios_valida(self):
        cfg = config.Config()
        config.aplicar_cambios(cfg, {"daily_time": "7:05", "update_ytdlp": "false", "max_lookup_errors": "5"})
        self.assertEqual(cfg.hora(), (7, 5))
        self.assertFalse(cfg.update_ytdlp)
        self.assertEqual(cfg.max_lookup_errors, 5)
        for malo in ({"daily_time": "25:00"}, {"panel_token": "x"}, {"playlist_url": "https://x.com"},
                     {"filename_template": "{title}.mp3"}, {"log_retention_days": "-1"}):
            with self.assertRaises(ValueError, msg=malo):
                config.aplicar_cambios(config.Config(), malo)

    def test_cargar_crea_token_y_guarda(self):
        cfg = config.cargar()
        self.assertTrue(cfg.panel_token)
        self.assertEqual(config.cargar().panel_token, cfg.panel_token)
        self.assertNotIn("panel_token", cfg.publica())


class Horario(unittest.TestCase):
    def setUp(self):
        self.cfg = config.Config(daily_time="10:00")

    def test_sin_historial_toca_la_de_hoy_o_ayer(self):
        ahora = dt.datetime(2026, 11, 22, 9, 0)
        self.assertEqual(motor.proxima(self.cfg, ahora, []), dt.datetime(2026, 11, 21, 10, 0))
        ahora = dt.datetime(2026, 11, 22, 11, 0)
        self.assertEqual(motor.proxima(self.cfg, ahora, []), dt.datetime(2026, 11, 22, 10, 0))

    def test_hecha_hoy_pasa_a_manana(self):
        ahora = dt.datetime(2026, 11, 22, 11, 0)
        hechas = [{"inicio": "2026-11-22T10:00:30", "codigo": 0}]
        self.assertEqual(motor.proxima(self.cfg, ahora, hechas), dt.datetime(2026, 11, 23, 10, 0))

    def test_fallo_de_red_reintenta(self):
        ahora = dt.datetime(2026, 11, 22, 10, 10)
        hechas = [{"inicio": "2026-11-22T10:00:00", "codigo": 1}]
        self.assertEqual(motor.proxima(self.cfg, ahora, hechas), dt.datetime(2026, 11, 22, 10, 30))

    def test_youtube_reintenta_pocas_veces(self):
        ahora = dt.datetime(2026, 11, 22, 11, 5)
        # El historial va del más reciente al más antiguo.
        hechas = [{"inicio": f"2026-11-22T{h}:00", "codigo": 2} for h in ("11:00", "10:30", "10:00")]
        self.assertEqual(motor.proxima(self.cfg, ahora, hechas[2:]), dt.datetime(2026, 11, 22, 10, 30))
        self.assertEqual(motor.proxima(self.cfg, ahora, hechas[1:]), dt.datetime(2026, 11, 22, 11, 0))
        self.assertEqual(motor.proxima(self.cfg, ahora, hechas), dt.datetime(2026, 11, 23, 10, 0))


class Syncthing(unittest.TestCase):
    def test_lee_config_xml(self):
        xml = Path(_TMP) / "config.xml"
        xml.write_text("""<configuration version="37">
  <folder id="abcde-12345" label="Musica" path="D:\\Musica" type="sendreceive">
    <device id="AAAAAAA-111"></device><device id="BBBBBBB-222"></device>
  </folder>
  <device id="AAAAAAA-111" name="PC"></device>
  <device id="BBBBBBB-222" name="Movil"></device>
  <gui enabled="true" tls="false"><address>0.0.0.0:8384</address><apikey>clave</apikey></gui>
</configuration>""", encoding="utf-8")
        st = syncthing.Syncthing.desde_config(xml)
        self.assertEqual(st.base, "http://127.0.0.1:8384")
        self.assertEqual(st.apikey, "clave")
        self.assertEqual(st._carpetas_xml[0]["devices"], ["AAAAAAA-111", "BBBBBBB-222"])
        self.assertEqual(st._dispositivos_xml["BBBBBBB-222"], "Movil")

    def test_misma_ruta(self):
        self.assertTrue(syncthing._misma_ruta("D:\\Musica Sync\\", "d:/musica sync")
                        if os.name == "nt" else syncthing._misma_ruta("/a/b/", "/a/b"))


class Spicetify(unittest.TestCase):
    def test_renderiza_plantilla(self):
        js = spicetify.renderizar("1a2B3c4D5e6F7g8H9i0JkL", True)
        self.assertIn('const PLAYLIST_ID = "1a2B3c4D5e6F7g8H9i0JkL";', js)
        self.assertIn("const FULL_SYNC = true;", js)
        self.assertIn(spicetify.MARCA, js)
        self.assertNotIn("__", js.split("(function")[0])


class Migracion(unittest.TestCase):
    def setUp(self):
        # Nunca tocar el ~/.spotdl real durante las pruebas.
        falso = Path(_TMP) / "spotdl-falso"
        falso.mkdir(exist_ok=True)
        (falso / "config.json").write_text('{"format": "mp3"}', encoding="utf-8")
        self.parche = mock.patch("pulsetop.paths.spotdl_dir", return_value=falso)
        self.parche.start()

    def tearDown(self):
        self.parche.stop()

    def test_exportar_e_importar(self):
        from pulsetop import migracion

        musica = Path(_TMP) / "musica"
        musica.mkdir(exist_ok=True)
        fichero = Path(_TMP) / "favoritas.spotdl"
        fichero.write_text(json.dumps({"type": "sync", "query": ["q"], "songs": []}), encoding="utf-8")
        cfg = config.cargar()
        config.aplicar_cambios(cfg, {"music_dir": str(musica), "sync_file": str(fichero),
                                     "playlist_url": "https://open.spotify.com/playlist/1a2B3c4D5e6F7g8H9i0JkL"})
        config.guardar(cfg)
        zip_ = migracion.exportar(Path(_TMP) / "exp.zip", eco=lambda *_: None)
        with zipfile.ZipFile(zip_) as z:
            self.assertIn("spotdl/sync.spotdl", z.namelist())
            self.assertNotIn("panel_token", z.read("pulsetop/config.json").decode())

        nueva = Path(_TMP) / "musica-nueva"
        otro = Path(_TMP) / "otro.spotdl"
        cfg2 = migracion.importar(zip_, music_dir=str(nueva), sync_file=str(otro), eco=lambda *_: None)
        self.assertEqual(cfg2.music_dir, str(nueva))
        self.assertTrue(nueva.is_dir())
        self.assertEqual(json.loads(otro.read_text(encoding="utf-8"))["type"], "sync")


if __name__ == "__main__":
    unittest.main()
