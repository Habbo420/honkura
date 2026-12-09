# Honkura

A self-hosted reading server for manga and books. It runs on a computer at home and lets
several people read from any browser on the home network or over Tailscale.

**Status: 0.0.2, Phase 1 in progress.** The server side of accounts, library, uploads (EPUB, PDF, CBZ, CBR),
folders, reading pages and progress sync works.
The web app (library screens and the two readers) is next.

## Run it for development (Fedora)

```bash
python3 -m venv .venv
.venv/bin/pip install -e 'backend[dev]'
.venv/bin/honkura serve          # http://localhost:8000/api/docs
```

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
