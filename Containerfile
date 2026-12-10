# Honkura server image. Works with Podman or Docker.

# 1. Build the web app.
FROM docker.io/library/node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# 2. The libraries the novel plugin runner needs.
FROM docker.io/library/node:22-slim AS novel
WORKDIR /runner
COPY backend/honkura/novelplugins/package.json backend/honkura/novelplugins/package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund

# 3. The server, serving the built web app.
FROM docker.io/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HONKURA_DATA_DIR=/data HONKURA_DB_DIR=/db HONKURA_FRONTEND_DIR=/app/web

# unar unpacks CBR (RAR) comic files.
# WITH_CALIBRE=true also installs Calibre (about 500 MB more) for the best PDF -> EPUB conversion.
ARG WITH_CALIBRE=false
ENV QT_QPA_PLATFORM=offscreen
RUN apt-get update \
 && apt-get install -y --no-install-recommends unar \
 && if [ "$WITH_CALIBRE" = "true" ]; then apt-get install -y --no-install-recommends calibre; fi \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/ /app/backend/
COPY --from=web /web/dist /app/web/
# Node.js runs novel plugins (in a separate, locked-down process).
COPY --from=novel /usr/local/bin/node /usr/local/bin/node
RUN pip install --no-cache-dir /app/backend \
 && useradd --uid 1000 --create-home honkura \
 && mkdir -p /data /db && chown honkura:honkura /data /db

COPY --from=novel /runner/node_modules /usr/local/lib/honkura-node_modules
RUN ln -s /usr/local/lib/honkura-node_modules "$(python -c "import honkura.novelplugins as m, os; print(os.path.dirname(m.__file__))")/node_modules"

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh
# Starts as root only to fix folder ownership, then runs Honkura as the "honkura" user.
ENTRYPOINT ["docker-entrypoint.sh"]
VOLUME ["/data", "/db"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health')"
CMD ["honkura", "serve"]
