# install.ps1 - instala (o actualiza) PulseTop en Windows con un solo comando:
#
#   irm https://raw.githubusercontent.com/layncatto/pulsetop/main/install.ps1 | iex
#
# o, desde una copia del repositorio:
#
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#
# Que hace:
#   1) Instala uv (gestor de Python de Astral) si no lo tienes.
#   2) Con uv, instala PulseTop en su propio entorno con Python 3.13, spotDL y yt-dlp.
#      No toca tu Python ni tus paquetes.
#   3) Lanza el asistente 'pulsetop configurar' (ffmpeg, deno, Spicetify, Syncthing,
#      arranque con Windows) y abre la bandeja.

param(
    [string]$Repo = 'layncatto/pulsetop',
    [string]$Rama = 'main',
    [switch]$SinConfigurar
)

$ErrorActionPreference = 'Stop'

function Paso([string]$texto) { Write-Host "`n==> $texto" -ForegroundColor Magenta }

# 1) uv
Paso 'Comprobando uv'
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host 'Instalando uv (https://docs.astral.sh/uv/)...'
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}
uv --version

# 2) PulseTop: desde esta carpeta si es una copia del repo, si no desde GitHub.
#    El zip de GitHub evita necesitar git instalado.
$aqui = if ($PSScriptRoot) { $PSScriptRoot } else { $null }
if ($aqui -and (Test-Path (Join-Path $aqui 'pyproject.toml'))) {
    $origen = $aqui
} else {
    $origen = "https://github.com/$Repo/archive/refs/heads/$Rama.zip"
}
Paso "Instalando PulseTop desde $origen"
uv tool install --python 3.13 --force --reinstall $origen
if ($LASTEXITCODE -ne 0) { throw "uv tool install fallo ($LASTEXITCODE)" }
uv tool update-shell | Out-Null
$bin = (uv tool dir --bin).Trim()
$env:Path = "$bin;$env:Path"

# Si la bandeja ya estaba abierta, cierrala para que arranque la version nueva.
Get-Process pulsetopw -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

if ($SinConfigurar) {
    Write-Host "`nInstalado. Configuralo con:  pulsetop configurar"
    return
}

# 3) Asistente
Paso 'Configuracion'
pulsetop configurar

Paso 'Arrancando la bandeja'
Start-Process (Join-Path $bin 'pulsetopw.exe')
Write-Host "`nListo. Busca el corazon en la bandeja; el panel esta en http://127.0.0.1:8765/"
