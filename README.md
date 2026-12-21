# Ac2ality Digest

Digest de noticias para público joven: lee los RSS de los medios, agrupa las noticias que
cuentan lo mismo, las puntúa y las ordena por secciones. Incluye las tendencias de Google
("Lo más buscado") de varios países.

## Archivos

- `fetch_digest.py`: descarga, filtros, agrupación, puntuación y Google Trends.
- `configuracion_digest.json`: secciones, palabras clave y medios. Se edita desde la app
  (botón de ajustes), que guarda copias de seguridad.
- `app_codigo/`: la app de escritorio (pywebview + PyInstaller) y su interfaz (`web/`).
- `index.html`: versión para navegador, que lee `digest.json`.
- `.github/workflows/ac2ality_digest.yml`: actualiza `digest.json` cada día.
- `.github/workflows/build-apps.yml`: compila la app de Windows y Mac.

## Compilar la app para Windows y Mac

En GitHub: pestaña **Actions** > **Compilar apps de escritorio** > **Run workflow**.
En unos 10 minutos, los zips de Windows, Mac con Apple Silicon y Mac con Intel quedan en
la ejecución, en **Artifacts**.

Para publicarlos además en **Releases**, se crea una etiqueta de versión (por ejemplo
`v2.3.0`) y se sube a GitHub.

En el PC de Windows también se pueden generar los zips con doble clic en `generar_zips.bat`.

## Mac

La app de Mac no está firmada por Apple. La primera vez: clic derecho sobre la app > Abrir.
Si no deja, Ajustes del Sistema > Privacidad y seguridad > Abrir igualmente.
