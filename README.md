# Honkura

A self-hosted reading server for manga and books. It runs on a computer at home and lets
several people read from any browser on the home network or over Tailscale.

**Status: 0.0.5, Phase 2 done.** Web app with library, folders, uploads (EPUB, PDF, CBZ, CBR),
manga reader, EPUB reader, PDF reader, PDF -> EPUB conversion, reading progress synced between devices,
and account management. Phase 2 adds online sources (MangaDex first): browse and search, add a series,
download chapters to the server for offline reading, a Downloads page (pause, resume, retry, cancel),
and source settings for admins (languages, content ratings, data saver, order).

## Run it for development (Fedora)

```bash
python3 -m venv .venv
.venv/bin/pip install -e 'backend[dev]'
(cd frontend && npm install && npm run build)   # build the web app once
.venv/bin/honkura serve          # open http://localhost:8000
```

While working on the web app, run `npm run dev` in `frontend/` as well and open http://localhost:5173
(it sends API calls to the server on port 8000).

Files go to `./data` and the database to `./db` (change with `HONKURA_DATA_DIR` / `HONKURA_DB_DIR`).
The first account you register becomes the admin. After that, only the admin can create accounts.

Run the tests:

```bash
cd backend && ../.venv/bin/pytest
```

## Run it in a container

```bash
podman compose up -d        # or: docker compose up -d
```

To get the best PDF -> EPUB conversion, set `WITH_CALIBRE: "true"` in `compose.yaml` before building.
Without it, Honkura uses its own simpler converter (text only, no pictures).

Back up two folders: `data/` (your files) and `db/` (the database).

Forgot the admin password?

```bash
.venv/bin/honkura reset-password NAME
# in a container:  podman compose exec app honkura reset-password NAME
```

## Network

Honkura is not meant to be reachable from the internet. Friends outside the house should join
your Tailscale network and open `http://<server-name>:8000`.

## Legal

Honkura ships with no piracy sources, indexers or scrapers. You are responsible for what you add.
