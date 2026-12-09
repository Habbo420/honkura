# Honkura

A self-hosted reading server for manga and books. It runs on a computer at home and lets
several people read from any browser on the home network or over Tailscale.

**Status: 0.0.8, Phase 3 done.** Web app with library, folders, uploads (EPUB, PDF, CBZ, CBR),
manga reader, EPUB reader, PDF reader, PDF -> EPUB conversion, reading progress synced between devices,
and account management. Online sources: MangaDex (official API) built in, plus Mihon-style extensions
through Suwayomi-Server. Browse, search every source at once, download chapters for offline reading,
follow series (new chapters are found on a timer and downloaded), and fallback sources per series.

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

Back up two folders: `data/` (your files) and `db/` (the database). Also keep the `suwayomi`
volume if you use extensions: series added from them are remembered by Suwayomi's ids.

Forgot the admin password?

```bash
.venv/bin/honkura reset-password NAME
# in a container:  podman compose exec app honkura reset-password NAME
```

## Mihon-style extensions (Suwayomi)

`compose.yaml` also starts Suwayomi-Server, which runs Mihon-compatible extensions. Honkura talks to it;
nobody uses Suwayomi's own website (it is turned off and not published on a port).

1. In Honkura, open **Settings → Suwayomi**. The address is already `http://suwayomi:4567` in the container
   setup (for development, run Suwayomi yourself and use `http://localhost:4567`).
2. **Browse → Extensions → Repositories** (or Settings → Manage extensions): add a repository's index address (the same one Mihon uses).
3. **Extensions**: install the ones you want.
4. **Sources in Browse**: tick the sources (often one per language) that should appear in Browse.

If an extension breaks, its source gets an amber dot in Browse after three failures in a row.

## Following series and fallbacks

- **Follow** on a series page: every few hours (Settings → New chapters, default 6) Honkura asks the
  series' sources for new chapters and downloads them.
- **Sources** on a series page: link the same series on another source as a fallback. When a download
  fails, the Downloads page offers "Try from <other source>". Honkura never switches by itself.

## Network

Honkura is not meant to be reachable from the internet. Friends outside the house should join
your Tailscale network and open `http://<server-name>:8000`.

## Legal

Honkura ships with no piracy sources, indexers or scrapers. You are responsible for what you add.
