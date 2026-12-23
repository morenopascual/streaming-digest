#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ac2ality Digest — versión web (iPad, iPhone, Android y navegador).

Es la misma app de escritorio publicada en internet: reutiliza su servidor
(app/ac2ality_app.py), su interfaz (web/) y su filtro (fetch_digest.py), y añade
lo que necesita al estar fuera del ordenador:
  · Contraseña común para el equipo y sesión que dura 180 días en cada dispositivo.
  · Las rutas que solo tienen sentido en un ordenador quedan cerradas.
  · Al probar o leer medios, no se conecta a direcciones de la red interna.
Las noticias y los ajustes son comunes a todas las personas que entran. Las
noticias guardadas y el tema claro u oscuro se quedan en cada dispositivo.

Variables de entorno:
  AC2_CLAVE     contraseña de acceso, 10 caracteres como mínimo (obligatoria)
  AC2_DATA_DIR  carpeta donde se guardan las noticias y los ajustes
  PORT          puerto (8765 si no se indica)

Ejecutar:
  python app_codigo/servidor_web/servidor.py
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import ipaddress
import json
import os
import shutil
import socket
import sys
import threading
import time
import urllib.request
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import parse_qs, urlparse

CODE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE_DIR.parent))      # fetch_digest.py
sys.path.insert(0, str(CODE_DIR / "app"))     # ac2ality_app.py

import ac2ality_app as desktop  # noqa: E402
import fetch_digest  # noqa: E402

PASSWORD = os.environ.get("AC2_CLAVE", "")
MIN_PASSWORD = 10
COOKIE = "ac2_sesion"
SESSION_SECONDS = 180 * 24 * 3600
MAX_FAILURES, FAILURE_WINDOW = 30, 600        # intentos fallidos cada 10 minutos, entre todos
MAX_FEED_BYTES = 25 * 1024 * 1024
PUBLIC_FILES = ("/manifest.webmanifest", "/icons/apple-touch-icon.png", "/icons/icon-192.png",
                "/icons/icon-512.png", "/icons/icon-maskable-512.png")


# ─── Sesión ──────────────────────────────────────────────────────────────────

_failures: list[float] = []
_failures_lock = threading.Lock()


def _sign(expires: str) -> str:
    """Firmada con la contraseña: al cambiarla se cierran todas las sesiones."""
    key = hashlib.sha256(b"ac2ality-digest|" + PASSWORD.encode("utf-8")).digest()
    return hmac.new(key, expires.encode("ascii", "ignore"), hashlib.sha256).hexdigest()


def new_session() -> str:
    expires = str(int(time.time()) + SESSION_SECONDS)
    return f"{expires}.{_sign(expires)}"


def valid_session(value: str) -> bool:
    expires, _, signature = value.partition(".")
    if not (expires.isascii() and expires.isdigit() and len(expires) < 12 and signature.isascii()):
        return False
    return hmac.compare_digest(signature, _sign(expires)) and int(expires) > time.time()


def too_many_failures() -> bool:
    with _failures_lock:
        limit = time.time() - FAILURE_WINDOW
        _failures[:] = [t for t in _failures if t > limit]
        return len(_failures) >= MAX_FAILURES


def check_password(candidate: str) -> bool:
    if hmac.compare_digest(candidate.encode("utf-8"), PASSWORD.encode("utf-8")):
        return True
    with _failures_lock:
        _failures.append(time.time())
    return False


# ─── Descarga de medios: solo direcciones públicas ───────────────────────────

def ensure_public(url: str) -> None:
    host = urlparse(url).hostname or ""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except (socket.gaierror, UnicodeError):
        return                                # no existe para este servidor: fallará al conectar
    for address in addresses:
        if not ipaddress.ip_address(address.split("%")[0]).is_global:
            raise URLError("dirección no permitida")


class PublicRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201
        ensure_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=fetch_digest._SSL_CONTEXT), PublicRedirects)


def open_public_url(url: str, timeout: int) -> bytes:
    ensure_public(url)
    request = urllib.request.Request(url, headers={"User-Agent": fetch_digest.USER_AGENT})
    with _OPENER.open(request, timeout=timeout) as response:
        return response.read(MAX_FEED_BYTES)


fetch_digest._open_url = open_public_url


# ─── Ajustes en la carpeta de datos ──────────────────────────────────────────

def use_data_dir_config() -> None:
    """Los ajustes se guardan con los datos; la primera vez se copian los que trae la app."""
    target = desktop.DATA_DIR / "configuracion_digest.json"
    marker = desktop.DATA_DIR / ".ajustes_iniciados"
    bundled = Path(fetch_digest.CONFIG_PATH)
    if not marker.exists():
        if not target.exists() and bundled.exists():
            shutil.copyfile(bundled, target)
        marker.touch()
    fetch_digest.CONFIG_PATH = str(target)
    fetch_digest.CONFIG_BACKUP_DIR = str(desktop.DATA_DIR / "copias_seguridad" / "configuracion")
    fetch_digest.load_config()


# ─── Página de acceso ────────────────────────────────────────────────────────

LOGIN_PAGE = """<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
  <meta name="robots" content="noindex, nofollow" />
  <title>Ac2ality Digest</title>
  <meta name="theme-color" content="#07101E" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <meta name="apple-mobile-web-app-title" content="Ac2ality" />
  <link rel="apple-touch-icon" href="/icons/apple-touch-icon.png" />
  <link rel="icon" type="image/png" sizes="192x192" href="/icons/icon-192.png" />
  <link rel="manifest" href="/manifest.webmanifest" />
  <style>
    * { box-sizing: border-box; margin: 0; }
    body { min-height: 100vh; min-height: 100dvh; display: grid; place-items: center; padding: 24px;
      background: #07101E; color: #fff; font: 16px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    form { width: min(380px, 100%); display: grid; gap: 14px; }
    .logo { font-size: 44px; font-weight: 800; letter-spacing: -2px; line-height: 1; }
    .logo span { color: #01B0F5; }
    p { color: rgba(255, 255, 255, .72); }
    label { font-weight: 600; margin-top: 10px; }
    input, button { width: 100%; height: 50px; border-radius: 12px; font: inherit; }
    input { padding: 0 14px; border: 1px solid rgba(255, 255, 255, .25); background: rgba(255, 255, 255, .08); color: #fff; }
    button { border: 0; background: #01B0F5; color: #07101E; font-weight: 700; }
    :focus-visible { outline: 3px solid #DFE9FF; outline-offset: 2px; }
    .error { color: #FFB4B4; font-weight: 600; }
  </style>
</head>
<body>
  <form method="post" action="/entrar">
    <div class="logo" aria-label="ac2ality">ac<span>2</span>ality</div>
    <p>Digest de noticias</p>
    <!--ERROR-->
    <label for="clave">Contraseña del equipo</label>
    <input id="clave" name="clave" type="password" autocomplete="current-password" required autofocus />
    <button type="submit">Entrar</button>
  </form>
</body>
</html>
"""


# ─── Servidor ────────────────────────────────────────────────────────────────

class WebHandler(desktop.Handler):
    timeout = 60                              # una conexión parada no ocupa un hilo para siempre

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        super().end_headers()

    # ── utilidades ──
    def _send_body(self, body: bytes, content_type: str, status: int = 200) -> None:
        zipped = len(body) > 1024 and "gzip" in self.headers.get("Accept-Encoding", "")
        if zipped:
            body = gzip.compress(body, 5)
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Vary", "Accept-Encoding")
        if zipped:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, payload: Any, status: int = 200) -> None:
        self._send_body(json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8", status)

    def _authorized(self) -> bool:
        try:
            morsel = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except CookieError:
            return False
        return bool(morsel) and valid_session(morsel.value)

    def _redirect(self, location: str, cookie: str | None = None) -> None:
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", location)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _login_page(self, error: str = "", status: int = 200) -> None:
        note = f'<p class="error" role="alert">{error}</p>' if error else ""
        self._send_body(LOGIN_PAGE.replace("<!--ERROR-->", note).encode("utf-8"),
                        "text/html; charset=utf-8", status)

    # ── GET ──
    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/salud":
            return self._send_json({"ok": True})
        if path in PUBLIC_FILES:
            return self._serve_file(path)
        if path == "/entrar":
            return self._redirect("/") if self._authorized() else self._login_page()
        if not self._authorized():
            if path in ("/", "/index.html"):
                return self._redirect("/entrar")
            return self._send_json({"error": "Hay que entrar con la contraseña"}, 401)
        if path in ("/sw.js", "/app.js", "/styles.css"):
            return self._serve_file(path)
        if path in ("/", "/index.html", "/digest.json", "/api/status", "/api/config"):
            return super().do_GET()
        return self._send_json({"error": "No existe"}, 404)

    def _serve_file(self, path: str) -> None:
        self._send_body((desktop.WEB_DIR / path.lstrip("/")).read_bytes(),
                        self.guess_type(path))

    def _serve_index(self) -> None:
        html = (desktop.WEB_DIR / "index.html").read_text(encoding="utf-8")
        html = html.replace("<!--AC2_RUNTIME-->", '<meta name="ac2-runtime" content="server">', 1)
        self._send_body(html.encode("utf-8"), "text/html; charset=utf-8")

    def _serve_digest(self) -> None:
        try:
            body = desktop.DIGEST_PATH.read_bytes()
        except FileNotFoundError:
            return self._send_json({"error": "Todavía no hay noticias"}, 404)
        self._send_body(body, "application/json; charset=utf-8")

    # ── POST ──
    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/entrar":
            return self._login()
        if not self._authorized():
            return self._send_json({"error": "Hay que entrar con la contraseña"}, 401)
        if path in ("/api/open", "/api/export"):      # solo en la app de escritorio
            return self._send_json({"error": "No disponible en la versión web"}, 404)
        return super().do_POST()

    def _login(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if not 0 < length <= 4096:
            return self._login_page("Escribe la contraseña.", 400)
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        if too_many_failures():
            return self._login_page("Demasiados intentos. Espera unos minutos y vuelve a probar.", 429)
        if not check_password(form.get("clave", [""])[0]):
            return self._login_page("La contraseña no es correcta.", 401)
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto", "") == "https" else ""
        return self._redirect("/", f"{COOKIE}={new_session()}; Path=/; Max-Age={SESSION_SECONDS}; "
                                   f"HttpOnly; SameSite=Lax{secure}")


def main() -> int:
    if len(PASSWORD) < MIN_PASSWORD:
        print(f"Falta la contraseña: define AC2_CLAVE con {MIN_PASSWORD} caracteres o más.", file=sys.stderr)
        return 1
    use_data_dir_config()
    port = int(os.environ.get("PORT") or 8765)
    server = ThreadingHTTPServer(("0.0.0.0", port), WebHandler)
    server.daemon_threads = True
    print(f"{desktop.APP_NAME} {desktop.APP_VERSION} (web) en el puerto {port} · datos: {desktop.DATA_DIR}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
