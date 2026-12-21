#!/bin/bash
# Opcional: genera "Ac2ality Digest.app" (sin ventana de Terminal) en la carpeta dist/.
# Hay que ejecutarlo en un Mac, después de haber abierto la app una vez.
cd "$(dirname "$0")" || exit 1
ENV_DIR="$HOME/Library/Application Support/Ac2ality Digest/entorno"
"$ENV_DIR/bin/python" -m pip install --quiet "pyinstaller>=6.6" || exit 1
"$ENV_DIR/bin/python" -m PyInstaller app/ac2ality.spec --noconfirm --clean --distpath dist --workpath build \
  && cp fetch_digest.py configuracion_digest.json "dist/" && echo "Listo: dist/Ac2ality Digest.app"
