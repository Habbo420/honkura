# Honkura

A self-hosted reading server for manga and books. It runs on a computer at home and lets
several people read from any browser on the home network or over Tailscale.

**Complete install-and-use guide: [docs/GUIDE.md](docs/GUIDE.md)** (from an empty Ubuntu server to reading, step by step).

<p align="center">
  <img src="docs/images/library-desktop.jpg" alt="The Honkura library on a computer" width="760"><br>
  <img src="docs/images/library-phone.jpg" alt="The Honkura library on a phone" width="220">
</p>

Web app with library, folders, uploads (EPUB, PDF, CBZ, CBR),
manga reader, EPUB reader, PDF reader, PDF -> EPUB conversion, reading progress synced between devices,
and account management. Online sources: Mihon-style extensions through Suwayomi-Server, novel plugins, websites you
browse, and torrents. Honkura ships with no sources of its own; you add the ones you choose. Browse, search every source at once, download chapters to the server,
follow series (new chapters are found on a timer and downloaded), and fallback sources per series.

## Run it for development

You need **Python 3.12 or newer**, **Node.js 22 or newer** (the web app build, and novel plugins) and git.
Optional: `unrar` or `unar` for CBR files, and Calibre for the best PDF to EPUB conversion.

Pick your system, install the tools, then run the commands for it.

### Fedora

```bash
sudo dnf install -y git python3 nodejs npm
python3 -m venv .venv
.venv/bin/pip install -e 'backend[dev]'
(cd frontend && npm install && npm run build)   # build the web app once
(cd backend/honkura/novelplugins && npm ci)     # only needed for novel plugins
.venv/bin/honkura serve                         # open http://localhost:8000
```

### Ubuntu (22.04 or 24.04)

Ubuntu 22.04 ships Python 3.10, which is too old: use 24.04, or install Python 3.12 from the deadsnakes PPA first.
The Node.js in Ubuntu's own packages is also too old, so get version 22 from NodeSource.

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip curl
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt install -y nodejs
python3 -m venv .venv
.venv/bin/pip install -e 'backend[dev]'
(cd frontend && npm install && npm run build)
(cd backend/honkura/novelplugins && npm ci)
.venv/bin/honkura serve                         # open http://localhost:8000
```

### Windows 10 or 11

Install **Python 3.12+** (from python.org, tick "Add python.exe to PATH"), **Node.js 22 LTS** and **Git** from their
websites, or with winget in PowerShell: `winget install Python.Python.3.12 OpenJS.NodeJS.LTS Git.Git`. Then open a new
PowerShell window in the Honkura folder:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -e "backend[dev]"
cd frontend; npm install; npm run build; cd ..
cd backend\honkura\novelplugins; npm ci; cd ..\..\..
.venv\Scripts\honkura serve                    # open http://localhost:8000
```

If PowerShell refuses to run `npm`, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
I have only tested Honkura on Linux. Windows should work for development, but if you hit a problem, the most reliable
route on Windows is **WSL**: install Ubuntu from the Microsoft Store (`wsl --install` in an administrator PowerShell)
and follow the Ubuntu steps inside it. To run Honkura as a real server, use the container route below or the
[guide](docs/GUIDE.md), not Windows.

### Every system

While working on the web app, run `npm run dev` in `frontend/` as well and open http://localhost:5173
(it sends API calls to the server on port 8000).

Files go to `./data` and the database to `./db` (change with `HONKURA_DATA_DIR` / `HONKURA_DB_DIR`).
The first account you register becomes the admin. After that, only the admin can create accounts.

Run the tests:

```bash
cd backend && ../.venv/bin/pytest      # Windows: ..\\.venv\\Scripts\\pytest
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

**Updating from a web page instead of SSH:** see section 2.5 (Method A) of the [guide](docs/GUIDE.md) (GitHub builds the image, Portainer pulls it).

## Putting it on a server

**Full step-by-step guide for an Ubuntu server: [docs/GUIDE.md](docs/GUIDE.md).** The short version:

On the server (any Linux box with Podman or Docker and git):

```bash
git clone <your repo address> honkura && cd honkura
cp .env.example .env            # optional settings, see below
podman compose up -d --build    # first build takes a few minutes (needs `podman-compose` or `docker compose` installed)
```

Then open `http://<server>:8000` and register: the first account becomes the admin. This starts Honkura, Suwayomi
(extensions) and Transmission (torrents); nothing else needs setting up. Files live in `data/` and the database in
`db/` next to `compose.yaml`, so put those folders on your RAID array (or change the paths in `compose.yaml`).

- **Reach it only through Tailscale.** The simplest way to get https (needed for the installable phone app) is
  `tailscale serve --bg 8000` on the server, then open the address it prints and set `HONKURA_SECURE_COOKIES=true` in
  `.env`. Don't open port 8000 to the internet.
- **Torrents:** Transmission needs port 51413 (TCP and UDP) open on your router or firewall for good speeds. It works
  without, just slower. Pasted torrents land in `data/staging` and are imported into the library.
- **Updating:** `git pull && podman compose up -d --build`. The database upgrades itself on start.
- **Memory:** Suwayomi needs roughly 0.5-1 GB. Remove the `suwayomi` service from `compose.yaml` if you only want
  novels, websites and torrents.
- **Novel plugins** work in the container (Node.js is built in).

## Mihon-style extensions (Suwayomi)

`compose.yaml` also starts Suwayomi-Server, which runs Mihon-compatible extensions. Honkura talks to it;
nobody uses Suwayomi's own website (it is turned off and not published on a port).

1. In Honkura, open **Settings → Suwayomi**. The address is already `http://suwayomi:4567` in the container
   setup (for development, run Suwayomi yourself and use `http://localhost:4567`).
2. **Extensions** (in the main menu) **→ Repositories**: add a repository's index address (the same one Mihon uses).
3. **Extensions**: install the ones you want.
4. **Sources in Browse**: tick the sources (often one per language) that should appear in Browse.

If an extension breaks, its source gets an amber dot in Browse after three failures in a row.

## Novels (plugins)

Next to manga extensions, **Extensions → Novel plugins** runs plugins in the LNReader format, so novels work the
same way manga does: browse, search, read online, optionally download, and reading progress.

1. You need Node.js 22 or newer on the server (the container image already has it). In development run
   `npm ci` once in `backend/honkura/novelplugins`.
2. **Extensions → Novel plugins**: paste the address of a plugin list (a JSON file). Honkura ships no plugins and no
   list; the LNReader project publishes one at
   `https://raw.githubusercontent.com/LNReader/lnreader-plugins/plugins/v3.0.0/.dist/plugins.min.json`.
3. Install a plugin. It appears in Browse as "<name> (novels)". Novels are marked NOVEL in the library.

Things to know:
- A plugin is someone else's code. It runs in a separate Node.js process that can only read its own folder and is
  not allowed to reach addresses on your home network or this machine; it can only talk to the public internet.
- Websites that ask visitors to prove they are human (Cloudflare and similar) won't work, and sites change, so some
  plugins will break from time to time. In a test of 14 random English plugins about 9 returned novels.
- Chapter text is cleaned before it is saved or shown (no scripts, styles or images). Downloaded chapters live in
  `data/novels/<Title>/` as small HTML files.

## Reading without downloading

Downloading is optional. On a source's preview page every chapter has a **Read** button: the server fetches the pages
from the source as you turn them, and nothing is added to your library or stored (the series is only noted so your
place can be remembered). In a library series, chapters that are not downloaded yet can be opened too and say
"read online"; use **Download** only for the ones you want to keep, read when the source is down, or want a copy on the server.
Reading online needs the source to be working, and your reading position and read marks work as usual.

## Following series and fallbacks

- **Follow** on a series page: every few hours (Settings → New chapters, default 6) Honkura asks the
  series' sources for new chapters and downloads them.
- **Sources** on a series page: link the same series on another source as a fallback. When a download
  fails, the Downloads page offers "Try from <other source>". Honkura never switches by itself.

## Books through torrents

`compose.yaml` starts Transmission, a free open-source torrent program that needs no account. Honkura hands torrents to
it and imports the finished books. To use it: open a website tab in **Browse**, copy a magnet link (or save a
`.torrent` file) and paste it / drop it in the box. Progress is on the **Downloads** page; the book is matched with Open
Library and added to the library, and files it can't identify wait in the **Import inbox** (top of Downloads).
**Users**: tick "Use torrents" for the people who may use it (admins always can).

Finished files are linked (or copied) into the library, so Transmission keeps seeding; tick "Remove the torrent after
importing" in Settings → Torrents if you don't want that. If your torrent program runs somewhere else, or you
prefer qBittorrent, change it under **Settings → Torrents** (address, login, folder mapping).

Optional: `podman compose --profile torrents up -d` also starts Prowlarr, which lets you search for books by name in
**Browse → Torrents**. Honkura ships with no indexers: add the ones you choose in Prowlarr (`http://localhost:9696`,
API key under **Settings → General**) and enter the key under Connection details.

## Websites you read books from

A site that has no extension can still be a source. In **Browse**, press **+ Website** and enter its address. It
appears as a tab: Honkura shows the site inside the page, with a box above it for magnet links. Find a book, copy
its magnet link (right-click → "Copy link address"), paste it into the box, and it downloads and is added to your
library like any torrent. Honkura only remembers the address; it never visits the site itself.

Many sites refuse to be shown inside another page. For those, use **Open in a new tab**, copy the magnet link there and
paste it in Honkura. On an https address, **Let Honkura open magnet links** makes your browser send any magnet link you
click straight to Honkura (it asks before downloading). This needs the torrent services set up (see above).

## Reader apps (OPDS)

`/opds` is a standard book catalogue (OPDS 1.2). In KOReader, Moon+ Reader, Librera and similar apps, add a
catalogue with `https://<your address>/opds` and sign in with your Honkura user name and password. You can browse
newest, A to Z, by author, and search, and download EPUB/PDF files. Use it only over your private network or
Tailscale, because these apps send the password with every request.

## Backups

Honkura copies its database once a day into `data/backups/` (14 kept; change it in **Settings → Backups**), so
backing up the `data/` folder covers everything. **Back up now** and downloads are on the same card.
To go back to a copy: stop Honkura, then run

```
honkura restore honkura-20260101-030000.db.gz     # a file name from data/backups
```

The database that was replaced is kept next to it as `honkura.db.before-restore-…`. `honkura backup` makes one by hand.

## Do we need a native Android app?

Not now. The web app installs to the home screen, reads manga, EPUB and PDF, and
syncs the reading position; reader apps get the books through OPDS. A native app would add background
downloads while the phone is asleep, push notifications for new chapters and a "share to Honkura" button.
Build one only if one of those turns out to matter in daily use. The API is the same either way (login tokens
are already supported: `want_token` on login).

## Network

Honkura is not meant to be reachable from the internet. Friends outside the house should join
your Tailscale network and open `http://<server-name>:8000`.

## Legal

Honkura ships with no piracy sources, indexers or scrapers. You are responsible for what you add.

## Testing on phones

`frontend/e2e/mobile.mjs` opens every main screen on emulated phones (iPhone 13, Pixel 7, iPhone SE) and fails if a
page scrolls sideways, a tap target is under 44 px, or tapping the sides of the manga reader does not turn the page:

```
cd frontend && npm i --no-save playwright && npx playwright install chromium
HONKURA_URL=http://127.0.0.1:8000 HONKURA_USER=name HONKURA_PASS=password node e2e/mobile.mjs
```

## License

[MIT](LICENSE): free to use, change and share. Honkura ships with no sources; you are responsible for what you add to it.
