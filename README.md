# ♥ PulseTop

Le das ❤ a una canción en Spotify y al día siguiente está en tu móvil, como un
MP3 con letra, lista para [Namida](https://github.com/namidaco/namida) o
cualquier reproductor local.

PulseTop une en una sola app de Windows las piezas que hacen eso:

```mermaid
flowchart LR
    A["❤ en Spotify<br/>(PC o móvil)"] -->|"mirror-likes.js<br/>(Spicetify)"| B["Playlist normal<br/>«Favoritas»"]
    B -->|"spotDL + yt-dlp<br/>(cada día)"| C["Carpeta de música<br/>en el PC"]
    C -->|Syncthing| D["Móvil"]
    D --> E["Namida"]
```

| Pieza | Para qué | Quién la instala |
|---|---|---|
| [Spicetify](https://spicetify.app) + `mirror-likes.js` | Copia cada ❤ a una playlist normal, que spotDL puede leer sin iniciar sesión | `pulsetop configurar` (con winget) |
| [spotDL](https://github.com/spotDL/spotify-downloader) + [yt-dlp](https://github.com/yt-dlp/yt-dlp) | Busca cada canción en YouTube Music y la descarga con metadatos | PulseTop, en su propio entorno |
| ffmpeg y deno | Convertir el audio; YouTube exige deno a yt-dlp | `pulsetop configurar` (vía spotDL) |
| [Syncthing](https://syncthing.net) | Llevar la carpeta al móvil, por tu red, sin nube | Usa el tuyo; si no hay, lo instala con winget |

Lo que añade PulseTop encima:

- **Sincroniza solo cada día** a la hora que digas, y si el PC estaba apagado lo hace al encenderlo.
- **Actualiza yt-dlp antes de cada sync** (YouTube rompe las versiones viejas cada pocos meses).
- **Avisa de verdad cuando falla.** spotDL devuelve «todo bien» aunque fallen canciones; PulseTop lee sus errores y te lo dice con una notificación.
- **Habla con Syncthing**: le pide escanear tras descargar, te enseña si el móvil ya tiene todo y **no descarga mientras Syncthing aún está recibiendo la biblioteca** (en un PC recién migrado eso crearía copias duplicadas).
- **Panel web local** (`http://127.0.0.1:8765/`) con estado, historial, logs, ajustes y diagnóstico.
- **Migración a otro PC** con `pulsetop exportar` / `pulsetop importar`.

Todo corre en tu PC. Lo único que sale a Internet es lo que ya usaba cada pieza:
Spotify (la lista de canciones), YouTube Music (el audio) y los proveedores de letras.

## Instalar

En PowerShell:

```powershell
irm https://raw.githubusercontent.com/layncatto/pulsetop/main/install.ps1 | iex
```

El instalador pone [uv](https://docs.astral.sh/uv/) si no lo tienes, instala PulseTop con su
propio Python 3.13 (no toca el tuyo) y lanza el asistente `pulsetop configurar`, que:

1. Te pide el enlace de la playlist que recibe tus ❤ (crea una playlist normal en Spotify si no la tienes).
2. El fichero `.spotdl` (el registro de lo ya descargado; si ya usabas `spotdl sync`, indica el tuyo).
3. La carpeta de música, eligiéndola entre tus carpetas de Syncthing.
4. La hora diaria.
5. Descarga ffmpeg y deno si faltan.
6. Instala Spicetify (si quieres) y la extensión `mirror-likes.js`, y la aplica.
7. Añade la carpeta a Syncthing y la comparte con el móvil, si aún no lo está.
8. Deja PulseTop arrancando con Windows en la bandeja.

> Spicetify necesita el Spotify de escritorio descargado de spotify.com; el de Microsoft
> Store no vale. Cuando Spotify se actualiza, Spicetify puede desactivarse: el diagnóstico
> lo detecta y se arregla con `pulsetop spicetify --aplicar`.

## Uso diario

No hay que hacer nada: el corazón de la bandeja sincroniza a su hora.

- **Rojo**: la última sincronización fue bien. **Azul**: sincronizando. **Ámbar**: revisa (pasa el ratón o abre el panel).
- Clic en el icono → panel. Menú → sincronizar ahora, abrir la carpeta, ver el último log.

Desde la consola:

```powershell
pulsetop                 # estado: última y próxima sincronización
pulsetop sincronizar     # sincroniza ahora, viendo la salida de spotDL
pulsetop diagnostico     # comprueba todas las piezas y dice cómo arreglar lo que falle
pulsetop configurar      # vuelve a pasar el asistente
pulsetop spicetify --aplicar
pulsetop arranque on|off
```

### Qué significa cada resultado

| Código | Significado | Qué hacer |
|---|---|---|
| 0 | Todo bien (como mucho alguna canción sin equivalente en YouTube) | Nada |
| 1 | spotDL se cayó entero: sin red, Spotify caído, límite de la API… | Se reintenta solo cada 30 min |
| 2 | YouTube rechaza algunas descargas: control antibots («confirma que no eres un bot») o yt-dlp desfasado | Se reintenta solo cada 30 min, hasta 3 veces al día; lo que quede, al día siguiente |
| 3 | Varias canciones sin encontrar o sin datos de Spotify | Mira en el log cuáles |
| 4 | No se ha sincronizado: falta configuración o Syncthing aún está recibiendo | Se reintenta solo cada 30 min |

## Llevarlo a otro PC

En el PC viejo:

```powershell
pulsetop exportar D:\pulsetop-migracion.zip --con-syncthing
```

El zip lleva la config de PulseTop, el fichero `.spotdl`, la config de spotDL y, con
`--con-syncthing`, la identidad de Syncthing (así el móvil ve al PC nuevo como el mismo
dispositivo y no hay que emparejar otra vez). **Lleva tokens y claves: no lo subas a ningún sitio.**
La música no va dentro.

En el PC nuevo:

1. Instala PulseTop con el comando de arriba, pero cuando arranque el asistente, ciérralo (Ctrl+C).
2. Si vas a pasar la identidad de Syncthing: instala Syncthing y ciérralo (icono → Exit).
3. Importa, indicando las rutas nuevas si cambian las letras de unidad:
   ```powershell
   pulsetop importar D:\pulsetop-migracion.zip --con-syncthing --musica "E:\Musica"
   ```
4. Arranca Syncthing y deja que traiga la música desde el móvil. PulseTop no descargará
   nada hasta que termine, para no duplicar canciones.
5. `pulsetop configurar` para instalar Spicetify y el arranque con Windows.
6. Apaga Syncthing en el PC viejo: dos equipos con la misma identidad no pueden estar
   conectados a la vez.

## Para desarrollar

```powershell
git clone https://github.com/layncatto/pulsetop
cd pulsetop
uv run --python 3.13 python -m unittest discover -s tests
$env:PULSETOP_HOME = "$PWD\.prueba"   # config y logs aislados
uv run --python 3.13 pulsetop diagnostico
```

Con `PULSETOP_HOME` toda la config, el historial y los logs van a esa carpeta (útil para
probar sin tocar tu instalación).

## Aviso

PulseTop solo automatiza herramientas que ya existen. Descarga únicamente música que tengas
derecho a descargar y respeta los términos de los servicios que uses.

Licencia MIT.
