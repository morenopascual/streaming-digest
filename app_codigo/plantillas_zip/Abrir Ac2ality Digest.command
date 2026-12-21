#!/bin/bash
# Abre Ac2ality Digest en Mac. La primera vez prepara lo que necesita (1 o 2 minutos).
cd "$(dirname "$0")" || exit 1
ENV_DIR="$HOME/Library/Application Support/Ac2ality Digest/entorno"

if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  osascript -e 'display dialog "Ac2ality Digest necesita Python 3.10 o superior.\n\nDescárgalo de python.org, instálalo y vuelve a abrir este archivo." buttons {"Abrir python.org"} default button 1 with title "Ac2ality Digest"' >/dev/null 2>&1
  open "https://www.python.org/downloads/macos/"
  exit 1
fi

if [ ! -x "$ENV_DIR/bin/python" ] || ! "$ENV_DIR/bin/python" -c 'import feedparser, webview' 2>/dev/null; then
  echo "Preparando Ac2ality Digest por primera vez (1 o 2 minutos)…"
  mkdir -p "$(dirname "$ENV_DIR")"
  python3 -m venv "$ENV_DIR" \
    && "$ENV_DIR/bin/python" -m pip install --quiet --upgrade pip \
    && "$ENV_DIR/bin/python" -m pip install --quiet -r requirements.txt \
    || { echo; echo "No se pudo preparar la app. Revisa la conexión a internet y vuelve a intentarlo."; read -r -p "Pulsa Intro para cerrar."; exit 1; }
fi

echo "Abriendo Ac2ality Digest… (puedes minimizar esta ventana; no la cierres mientras usas la app)"
"$ENV_DIR/bin/python" app/ac2ality_app.py
