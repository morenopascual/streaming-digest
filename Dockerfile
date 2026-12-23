# Versión web de Ac2ality Digest, para cualquier servidor con Docker:
#   docker build -t ac2ality-digest .
#   docker run -d --restart unless-stopped -p 8765:8765 -e AC2_CLAVE="..." -v ac2ality-datos:/datos ac2ality-digest
# Hace falta HTTPS delante (el proxy de la empresa, Caddy, nginx…) para instalarla en el iPad.
FROM python:3.13-slim
WORKDIR /app
COPY app_codigo/servidor_web/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY fetch_digest.py configuracion_digest.json ./
COPY app_codigo/app/ac2ality_app.py app_codigo/app/
COPY app_codigo/web app_codigo/web
COPY app_codigo/servidor_web/servidor.py app_codigo/servidor_web/
RUN useradd --system digest && mkdir /datos && chown digest /datos
ENV AC2_DATA_DIR=/datos PORT=8765 PYTHONUNBUFFERED=1
USER digest
VOLUME /datos
EXPOSE 8765
CMD ["python", "app_codigo/servidor_web/servidor.py"]
