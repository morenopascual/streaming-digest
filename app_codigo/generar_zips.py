#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Genera los zips para compartir la app (Windows y Mac) en la carpeta para_compartir/.
Usa siempre la versión actual: el .exe y _internal instalados, fetch_digest.py,
configuracion_digest.json y la interfaz de app_codigo/web.
Se lanza con doble clic en "generar_zips.bat", en la carpeta del proyecto.
"""
import os
import re
import stat
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # carpeta del proyecto
CODE = ROOT / "app_codigo"
TPL = CODE / "plantillas_zip"
OUT = ROOT / "para_compartir"
SKIP_DIRS = {"__pycache__", "copias_seguridad", "build", "dist"}


def files_in(folder: Path):
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            yield Path(root) / name


def add(z: zipfile.ZipFile, source: Path, arcname: str, unix: bool) -> None:
    info = zipfile.ZipInfo.from_file(source, arcname)
    info.compress_type = zipfile.ZIP_DEFLATED
    data = source.read_bytes()
    if unix:
        info.create_system = 3
        executable = arcname.endswith((".command", ".sh"))
        info.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
        if arcname.endswith((".command", ".sh", ".txt")):
            data = data.replace(b"\r\n", b"\n")
    z.writestr(info, data)


def check_sources() -> None:
    needed = [ROOT / "Ac2ality Digest.exe", ROOT / "_internal", ROOT / "fetch_digest.py",
              CODE / "web", CODE / "app" / "ac2ality_app.py", TPL]
    missing = [str(p) for p in needed if not p.exists()]
    if missing:
        sys.exit("Faltan archivos:\n  " + "\n  ".join(missing))
    # La interfaz instalada en _internal/web tiene que ser la misma que app_codigo/web.
    for f in (CODE / "web").iterdir():
        installed = ROOT / "_internal" / "web" / f.name
        if f.is_file() and (not installed.exists() or installed.read_bytes() != f.read_bytes()):
            print(f"Aviso: _internal/web/{f.name} no coincide con app_codigo/web: se usa la de app_codigo.")


def build_windows(path: Path) -> None:
    base = "Ac2ality Digest/"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        add(z, ROOT / "Ac2ality Digest.exe", base + "Ac2ality Digest.exe", False)
        for f in files_in(ROOT / "_internal"):
            rel = f.relative_to(ROOT).as_posix()
            if rel.startswith("_internal/web/"):
                continue                                  # se pone la interfaz de app_codigo
            add(z, f, base + rel, False)
        for f in files_in(CODE / "web"):
            add(z, f, base + "_internal/web/" + f.relative_to(CODE / "web").as_posix(), False)
        add(z, ROOT / "fetch_digest.py", base + "fetch_digest.py", False)
        if (ROOT / "configuracion_digest.json").exists():
            add(z, ROOT / "configuracion_digest.json", base + "configuracion_digest.json", False)
        add(z, TPL / "LEEME_windows.txt", base + "LEEME.txt", False)


def build_mac(path: Path) -> None:
    base = "Ac2ality Digest/"
    spec = (CODE / "app" / "ac2ality.spec").read_text(encoding="utf-8")
    spec = re.sub(r"pathex=\[str\(ROOT\.parent\)\],[^\n]*",
                  "pathex=[str(ROOT), str(ROOT.parent)],   # fetch_digest.py está junto a web/", spec)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        add(z, ROOT / "fetch_digest.py", base + "fetch_digest.py", True)
        if (ROOT / "configuracion_digest.json").exists():
            add(z, ROOT / "configuracion_digest.json", base + "configuracion_digest.json", True)
        for f in files_in(CODE / "web"):
            add(z, f, base + "web/" + f.relative_to(CODE / "web").as_posix(), True)
        add(z, CODE / "app" / "ac2ality_app.py", base + "app/ac2ality_app.py", True)
        for f in files_in(CODE / "app" / "assets"):
            add(z, f, base + "app/assets/" + f.name, True)
        info = zipfile.ZipInfo(base + "app/ac2ality.spec", datetime.now().timetuple()[:6])
        info.create_system, info.external_attr = 3, (stat.S_IFREG | 0o644) << 16
        z.writestr(info, spec.replace("\r\n", "\n"), zipfile.ZIP_DEFLATED)
        for name in ("Abrir Ac2ality Digest.command", "construir_app_mac.sh", "requirements.txt"):
            add(z, TPL / name, base + name, True)
        add(z, TPL / "LEEME_mac.txt", base + "LEEME.txt", True)


def main() -> None:
    check_sources()
    OUT.mkdir(exist_ok=True)
    for name, build in (("Ac2ality Digest - Windows.zip", build_windows), ("Ac2ality Digest - Mac.zip", build_mac)):
        target = OUT / name
        temp = target.with_suffix(".tmp")
        build(temp)
        with zipfile.ZipFile(temp) as z:
            if z.testzip() is not None:
                sys.exit(f"El zip {name} ha salido dañado; no se ha reemplazado el anterior.")
            count = len(z.namelist())
        os.replace(temp, target)
        print(f"Listo: {target.name}  ({target.stat().st_size / 1e6:.1f} MB, {count} archivos)")
    print(f"\nLos zips están en: {OUT}")


if __name__ == "__main__":
    main()
