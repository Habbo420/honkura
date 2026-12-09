# Honkura server image. Works with Podman or Docker.
FROM docker.io/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HONKURA_DATA_DIR=/data HONKURA_DB_DIR=/db

# unar unpacks CBR (RAR) comic files.
RUN apt-get update && apt-get install -y --no-install-recommends unar \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/ /app/backend/
RUN pip install --no-cache-dir /app/backend \
 && useradd --uid 1000 --create-home honkura \
 && mkdir -p /data /db && chown honkura:honkura /data /db

USER honkura
VOLUME ["/data", "/db"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health')"
CMD ["honkura", "serve"]
