# Ac2ality Digest

Digest de noticias para público joven: lee los RSS de los medios, agrupa las noticias que
cuentan lo mismo, las puntúa y las ordena por secciones. Incluye las tendencias de Google
("Lo más buscado") de varios países.

## Archivos

- `fetch_digest.py`: descarga, filtros, agrupación, puntuación y Google Trends.
- `configuracion_digest.json`: secciones, palabras clave y medios. Se edita desde la app
  (botón de ajustes), que guarda copias de seguridad.
- `app_codigo/`: la app de escritorio (pywebview + PyInstaller) y su interfaz (`web/`).
- `app_codigo/servidor_web/`: versión web para iPad, iPhone y Android, con contraseña.
- `index.html`: versión para navegador, que lee `digest.json`.
- `.github/workflows/ac2ality_digest.yml`: actualiza `digest.json` cada día.
- `.github/workflows/build-apps.yml`: compila la app de Windows y Mac.

## Compilar la app para Windows y Mac

En GitHub: pestaña **Actions** > **Compilar apps de escritorio** > **Run workflow**.
En unos 10 minutos, los zips de Windows, Mac con Apple Silicon y Mac con Intel quedan en
la ejecución, en **Artifacts**.

Para publicarlos además en **Releases**, se crea una etiqueta de versión (por ejemplo
`v2.4.0`) y se sube a GitHub.

En el PC de Windows también se pueden generar los zips con doble clic en `generar_zips.bat`.

## Versión web (iPad, iPhone, Android)

Es la misma app publicada en un servidor, con contraseña. Las noticias y los ajustes son
comunes a todo el equipo.

- **Render:** New > Blueprint, con este repositorio y la rama que tenga `render.yaml`. Pide la
  contraseña (`AC2_CLAVE`, 10 caracteres como mínimo) al crear el servicio.
- **Servidor propio:** con el `Dockerfile`; las instrucciones están dentro del archivo.
- **Probarla en el ordenador:** con `AC2_CLAVE` definida, `python app_codigo/servidor_web/servidor.py`
  y abrir http://localhost:8765.

En el iPad se abre la dirección en Safari, se entra con la contraseña y se elige
Compartir > Añadir a pantalla de inicio. Para cerrar todas las sesiones, basta con cambiar
`AC2_CLAVE`.

## Mac

La app de Mac no está firmada por Apple. La primera vez: clic derecho sobre la app > Abrir.
Si no deja, Ajustes del Sistema > Privacidad y seguridad > Abrir igualmente.
