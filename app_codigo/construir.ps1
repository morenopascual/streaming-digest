# Genera la app en %TEMP%\ac2-dist\Ac2ality Digest (exe + _internal).
# Para instalarla, cierra la app y copia ahí mismo el .exe y la carpeta _internal.
# Solo hace falta si cambia la app: los cambios en fetch_digest.py se aplican solos.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
# Carpetas de trabajo cortas: evitan el límite de 260 caracteres de las rutas de OneDrive.
py -m PyInstaller app/ac2ality.spec --noconfirm --clean --workpath "$env:TEMP\ac2-build" --distpath "$env:TEMP\ac2-dist"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller ha fallado" }
