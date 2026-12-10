# Host Honkura on an Ubuntu server

A complete walkthrough for running Honkura (your own manga, novel and book reading server) on an Ubuntu server that has
no screen, only a terminal. No programming knowledge is needed. Allow about 30 minutes.

**What you end up with**

- Honkura at `https://<your-server>.<your-tailnet>.ts.net` (and optionally `http://<server-ip>:8000` at home).
- Optional extras, all running in the background: manga extensions (Suwayomi) and a torrent program (Transmission).
- Reachable only from your own devices (and friends you invite) through Tailscale, never open to the internet.

**What you need**

- An Ubuntu server, 22.04 or 24.04, that you can reach with SSH and that has `sudo`.
- 2 GB of memory (4 GB if you keep the manga extensions service) and disk space for your library.
- A free Tailscale account (step 7). You can skip Tailscale if you only use it at home over plain `http`.

Lines starting with `$` are commands to type on the server; don't type the `$`.

---

## 1. Install a container tool

Honkura ships as containers (small sealed boxes that each hold one program, so nothing is installed loosely on your
server and everything is started and stopped together). The server only needs a container tool. Use **one** of these.

**Docker** (the usual choice on Ubuntu):

```bash
$ sudo apt update
$ sudo apt install -y git docker.io docker-compose-v2
$ sudo usermod -aG docker $USER      # then log out and back in
```

**or Podman:**

```bash
$ sudo apt update
$ sudo apt install -y git podman pipx
$ pipx install podman-compose
```

Below, `docker compose` is used. If you chose Podman, type `podman-compose` instead (for example
`podman-compose up -d --build`).

## 2. Download Honkura

```bash
$ git clone https://github.com/Habbo420/honkura.git
$ cd honkura
```

(If the repository is private, GitHub will ask you to log in. Use a personal access token as the password, or make the
repository public.)

## 3. Choose where your library lives

Honkura keeps your files in `data/` and its database in `db/`, both inside the `honkura` folder. Nothing to do if that
is where you want them; they are created on first start and Honkura sets their permissions itself.

Want your library on a bigger disk or RAID array? Mount it, then point the two paths in `compose.yaml`
(`./data:/data` and `./db:/db`) at it. Transmission downloads into `data/staging`, so keep that on the same disk as
`data`.

## 4. Settings file (optional)

```bash
$ cp .env.example .env
```

Leave it as it is for now. Step 7 explains the one setting in it.

## 5. Start it

```bash
$ docker compose up -d --build
```

The first run downloads and builds everything, which takes a few minutes. When it ends, check:

```bash
$ docker compose ps
$ curl http://localhost:8000/api/v1/health
```

The second command should print `"status":"ok"`.

This starts three things:

| Service        | What it does                                                    | Reachable from              |
|----------------|-----------------------------------------------------------------|-----------------------------|
| `app`          | Honkura itself (website, library, reader, downloads)            | port 8000                   |
| `suwayomi`     | Runs Mihon-style manga extensions for Honkura                   | only the app (no open port) |
| `transmission` | Downloads torrents (free, open source, no account)              | only the app and this server |

Not using manga extensions, or short on memory? Delete the whole `suwayomi:` block from `compose.yaml` before starting.

## 6. Create your account

On any computer on the same network, open `http://<server-ip>:8000` (find the address with `hostname -I`).

The **first account you create becomes the admin**. Everyone else is added later by the admin under
**Settings → Accounts**, so strangers can't sign up.

## 7. Add https with Tailscale (recommended)

Tailscale is a free private network (a VPN) that links your devices, so you can reach the server from anywhere without
opening it to the internet. It also gives you a real https certificate, which phones need to install Honkura as an app.

1. Create a free account at <https://tailscale.com>.
2. On the server:
   ```bash
   $ curl -fsSL https://tailscale.com/install.sh | sh
   $ sudo tailscale up
   ```
   It prints a login link. Open it in a browser on your PC and approve the server.
3. In the Tailscale admin page (<https://login.tailscale.com>), open **DNS** and enable **HTTPS Certificates**.
   While there, open the server's menu in the **Machines** list and choose **Disable key expiry**.
4. Serve Honkura over https:
   ```bash
   $ sudo tailscale serve --bg 8000
   ```
   It prints your address, like `https://myserver.tailnet-name.ts.net`.
5. Install the Tailscale app on your PC and phone and log in with the same account. Open that address. On a phone,
   use the browser menu's **Install app** / **Add to Home screen**.

**Which cookie setting?** In `.env`:

- `HONKURA_SECURE_COOKIES=false` (default): you can use **both** `http://<server-ip>:8000` at home and the https address.
- `HONKURA_SECURE_COOKIES=true`: only the https address works for logging in (a bit stricter). After changing, run
  `docker compose up -d`.

**Friends:** in the Tailscale admin page, open the server's menu and choose **Share**. They make their own free Tailscale
account, install the app and open your address. Then add their login under **Settings → Accounts**.

**Only through Tailscale?** To stop the plain `http://<server-ip>:8000` address working on your home network, change
the `app` port line in `compose.yaml` from `"8000:8000"` to `"127.0.0.1:8000:8000"` and run `docker compose up -d`.
`tailscale serve` keeps working.

## 8. Firewall

If you use `ufw`:

```bash
$ sudo ufw allow OpenSSH
$ sudo ufw allow 51413        # torrent traffic (TCP and UDP)
$ sudo ufw enable
```

Note that Docker publishes ports itself and can bypass `ufw`. That is why step 7 suggests binding port 8000 to
`127.0.0.1` when you only use Tailscale. For good torrent speeds also forward port 51413 (TCP and UDP) on your router.
Torrents work without it, just slower.

## 9. Fill your library

Everything below is done in the web app.

- **Upload:** the Upload button in the Library (EPUB, PDF, CBZ, CBR). PDFs can be converted to EPUB.
- **Manga extensions:** **Settings → Suwayomi** should say "Connected". Open **Extensions → Manga extensions**, add a
  repository address (Honkura ships with none; you choose and are responsible for what you add), install extensions,
  then tick sources under "Sources in Browse".
- **Novel plugins:** **Extensions → Novel plugins**, add the address of a plugin list (LNReader's is
  `https://raw.githubusercontent.com/LNReader/lnreader-plugins/plugins/v3.0.0/.dist/plugins.min.json`), install plugins.
  Sites protected by "verify you are human" checks won't work.
- **Websites and torrents:** in **Browse**, **+ Website** adds a site you read from. Copy a magnet link there, then open
  **Torrents** in the main menu and paste it (or drop a `.torrent` file). Honkura downloads it and adds the book to the
  library; files it can't identify wait in the **Import inbox** on the Downloads page. Admins turn torrents on for other
  people with "Use torrents" under **Settings → Accounts**. The torrent program's address is under
  **Settings → Torrents** and is already correct in this setup (`http://transmission:9091`).
- **Reader apps:** KOReader, Moon+ Reader and similar apps can read your books through the address shown in
  **Settings → Reader apps (OPDS)**.

Only download things you have the right to download.

## 10. Start on boot

- **Docker:** nothing to do. The containers restart on their own (including after a reboot).
- **Podman:** run these once so the containers come back after a reboot, even when you're not logged in (the `docker compose` commands in this guide become `podman-compose`):
  ```bash
  $ sudo loginctl enable-linger $USER
  $ systemctl --user enable --now podman-restart.service
  ```

## 11. Update

```bash
$ cd honkura
$ git pull
$ docker compose up -d --build
```

Your data is kept, and the database upgrades itself when the new version starts.

## 12. Backups

Back up these, and you can rebuild everything else:

- `data/` your files (books, manga, novels)
- `db/` the database (accounts, library, reading progress); Honkura also saves a daily copy under `data/backups/`
- the `suwayomi` volume, if you use manga extensions (it remembers the extension series)

Restore a database copy: stop Honkura (`docker compose stop app`), then
`docker compose run --rm -u honkura app honkura restore /data/backups/<file name>`, and start it again.

A RAID array protects you from a failed disk, but not from deleting something by mistake or a corrupted database, so
copy `data/` and `db/` somewhere else too.

Forgot the admin password? `docker compose exec -u honkura app honkura reset-password YOURNAME`

## Troubleshooting

| Problem | What to do |
|---|---|
| `Permission denied` on `data` or `db` | Honkura fixes folder permissions when it starts. Run `docker compose up -d` again and check `docker compose logs app`. |
| Can't stay logged in over `http://` | `HONKURA_SECURE_COOKIES=true` is set. Set it to `false`, or use the https address. |
| Torrents page says no program is set up, or "Could not reach Transmission" | Check `docker compose ps` shows `transmission` running. In Settings → Torrents the address should be `http://transmission:9091`. |
| "Honkura can't see the downloaded file" | Transmission and Honkura must see the same folder. Keep `./data/staging` mounted in both services as in `compose.yaml`. |
| Suwayomi says it can't connect | It needs about a minute to start. Check `docker compose logs suwayomi`. |
| Server runs out of memory | Remove the `suwayomi` service (see step 5). |
| Novel plugins say "Node.js not found" | Only happens outside the container. Inside it, Node is built in; rebuild with `--build`. |

Useful commands: `docker compose logs -f app` (live log), `docker compose restart app`, `docker compose down` (stop
everything, your data stays).

## Remove everything

```bash
$ docker compose down -v       # stops and deletes the suwayomi/transmission volumes
$ cd .. && rm -rf honkura      # also deletes data/ and db/, your library!
```
