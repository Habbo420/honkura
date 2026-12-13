# Honkura: the complete guide

Honkura is a reading server you run at home. It holds your manga, comics, novels and books, and lets you and the people
you choose read them from any phone, tablet or computer, with your place saved between devices.

This guide takes you from an empty Ubuntu server to a working Honkura, and then shows how to use every part of it.
You do not need to know how to program. If you can copy a command into a terminal, you can follow it.

**Contents**

1. [What you need](#1-what-you-need)
2. [Install on a server](#2-install-on-a-server)
3. [Open Honkura and make your account](#3-open-honkura-and-make-your-account)
4. [Reach it safely from anywhere (Tailscale, https)](#4-reach-it-safely-from-anywhere-tailscale-https)
5. [Using Honkura](#5-using-honkura)
6. [Updating, backups and everyday care](#6-updating-backups-and-everyday-care)
7. [Troubleshooting](#7-troubleshooting)
8. [Removing everything](#8-removing-everything)
9. [Safety and legal notes](#9-safety-and-legal-notes)

Lines that start with `$` are commands to type on the server. Do not type the `$`.

---

## 1. What you need

- **A server** running Ubuntu 22.04 or 24.04. It can have no screen: everything is done from a terminal over SSH, plus a
  web browser on another computer. You need `sudo` rights.
- **Memory:** 2 GB is enough, 4 GB or more is comfortable if you use manga extensions (they need about 0.5 to 1 GB).
- **Disk space** for your library. Put the library on your biggest disk or RAID array (see step 2.4).
- **A second computer or phone** on the same network, with a web browser.

**What gets installed.** Honkura runs as three small sealed programs ("containers") that are started together:

| Part | What it does | Reachable from |
|---|---|---|
| `app` | Honkura itself: the website, library, readers, downloads | port 8000 |
| `suwayomi` | Runs Mihon-style manga extensions for Honkura | only the app |
| `transmission` | Downloads torrents (free, open source, no account) | only the app and the server itself |

You can remove `suwayomi` if you do not want manga extensions, and `transmission` if you do not want torrents.

---

## 2. Install on a server

### 2.1 Log in and update the server

On your computer, open a terminal and connect (use your own user name, and the server's address in place of `SERVER-ADDRESS`; on a home network it looks like `192.168.x.x`, and your router's device list shows it):

```bash
$ ssh youruser@SERVER-ADDRESS
```

Then bring the server up to date:

```bash
$ sudo apt update && sudo apt upgrade -y
```

### 2.2 Install Docker

```bash
$ sudo apt install -y git docker.io docker-compose-v2
$ sudo usermod -aG docker $USER
```

Log out (`exit`) and log in again so the change takes effect. Check that it works:

```bash
$ docker --version
$ docker compose version
$ docker ps
```

All three should print without errors. `docker ps` shows an empty list at first.

*Prefer Podman?* It works too. Install `podman` and `podman-compose` instead and type `podman-compose` where this guide
says `docker compose`.

### 2.3 Turn on the firewall

A firewall blocks everything you have not allowed. **Allow SSH first**, or you lock yourself out.

```bash
$ sudo ufw allow 22/tcp
$ sudo ufw allow from YOUR-NETWORK to any port 8000 proto tcp
$ sudo ufw allow from YOUR-NETWORK to any port 9443 proto tcp
$ sudo ufw default deny incoming
$ sudo ufw default allow outgoing
$ sudo ufw enable
$ sudo ufw status verbose
```

Replace `YOUR-NETWORK` with your home network written as the first three parts of your computer's address followed by `.0/24`. For example, if your computer's address is `192.168.0.12`, type `192.168.0.0/24`. Port 8000 is Honkura and 9443 is Portainer (method A below). **Before closing your
terminal, open a second terminal and log in again to prove SSH still works.**

> **Know this about Docker:** Docker puts its published ports in front of the firewall, so `ufw` does not fully
> restrict ports that containers publish (8000, 9443, 51413). They are protected by your **router**, not by `ufw`.
> Never forward ports to this server on your router. If you want to reach it away from home, use Tailscale (part 4).

### 2.4 Choose where your library lives

Honkura keeps your files in a `data` folder and its database in a `db` folder. Pick a place and create both folders.
For example, in your home folder:

```bash
$ mkdir -p ~/honkura/data/staging ~/honkura/db
```

To use a bigger disk or a RAID array, mount it first and create the two folders there instead, for example
`/mnt/raid/honkura/data/staging` and `/mnt/raid/honkura/db`. Torrents download into `data/staging`, so keep it on the same
disk as `data`. **Write down the two full paths**; you need them below (`echo ~/honkura/data` prints one).

### 2.5 Pick a way to run it

There are two ways. Both give you the same Honkura.

| | **Method A: Portainer (recommended)** | **Method B: plain commands** |
|---|---|---|
| Install | A web page (Portainer) manages it | Three commands |
| Update | Change one number on a web page | `git pull` and rebuild over SSH |
| Server builds the program? | No, it downloads a finished copy | Yes (takes a few minutes) |
| Good for | Long-term, easy updates | Trying it out, developers |

#### Method A: Portainer and the ready-made image

GitHub builds Honkura for you and stores each numbered version as an **image**. Portainer is a web page that downloads
the version you choose.

**A1. Install Portainer (once).**

```bash
$ docker volume create portainer_data
$ docker run -d --name portainer --restart=always -p 9443:9443 \
    -v /var/run/docker.sock:/var/run/docker.sock -v portainer_data:/data portainer/portainer-ce:lts
$ docker ps
```

`docker ps` should list `portainer` with a status starting `Up`.

**A2. Get the one-time setup token.** Portainer asks for it on first use:

```bash
$ docker logs portainer 2>&1 | grep -i token
```

Copy the long string it prints.

**A3. Create the Portainer admin user.** On your computer, open `https://<server-ip>:9443` (note the **https**).
Your browser warns about the certificate because Portainer made its own: this is expected. In Firefox press
**Advanced, then Accept the Risk and Continue**. In Chrome press **Advanced, then Proceed**. Choose a username (not
`admin`), a password of at least 12 characters, paste the setup token, and press **Create user**. Do this within 5
minutes of starting Portainer. If you see "timed out", run `docker restart portainer`, get a new token with the command
above, and try again. Then press **Get Started** and click the **local** box.

**A4. Create the Honkura stack.**

1. Open <https://raw.githubusercontent.com/Habbo420/honkura/main/deploy/stack.yaml>, press **Ctrl+A**, then **Ctrl+C**.
2. In Portainer: **Stacks, then + Add stack**.
3. **Name:** `honkura` (exactly, lower case).
4. **Build method:** **Web editor**. Paste the file you copied (**Ctrl+V**).
5. Scroll to **Environment variables**, press **Advanced mode**, and paste this, with your own two paths from step 2.4:
   ```
   IMAGE_TAG=0.0.38
   HOST_DATA_PATH=/home/youruser/honkura/data
   HOST_DB_PATH=/home/youruser/honkura/db
   SECURE_COOKIES=false
   ```
   `IMAGE_TAG` is the Honkura version to run. Use the newest number on the
   [Releases/Actions page](https://github.com/Habbo420/honkura/actions) (the green builds). `SECURE_COOKIES=false` lets you
   sign in over plain `http://` at home; see part 4 for the https option.
6. Press **Deploy the stack**. After about a minute the stack shows green **running** with three containers.

If the deploy says `denied` or `unauthorized`, the image is private. The project owner must open the package settings
(<https://github.com/users/Habbo420/packages/container/honkura/settings>) and set the visibility to **Public**.

#### Method B: plain commands (build on the server)

```bash
$ git clone https://github.com/Habbo420/honkura.git
$ cd honkura
$ cp .env.example .env
$ docker compose up -d --build
```

The first run takes a few minutes. This keeps the files in `honkura/data` and `honkura/db` inside the downloaded folder
(use method A, or edit the two paths in `compose.yaml`, if you want them elsewhere). If you only use Tailscale, you can
also remove the `suwayomi:` block from `compose.yaml` first to save memory.

### 2.6 Check that it is running

```bash
$ docker ps
$ curl http://localhost:8000/api/v1/health
```

`docker ps` should list `app`, `suwayomi` and `transmission` as running. The `curl` should print `"status":"ok"`.
The app takes about a minute to become healthy on the first start.

---

## 3. Open Honkura and make your account

On any computer or phone on your home network, open `http://<server-ip>:8000`. Find the address with `hostname -I`
on the server (use the first one).

The **first account you create becomes the admin**. After that, nobody can sign up on their own: the admin adds everyone
else under **Settings, then Accounts** (section 5.1). The admin account is the only one that sees the **Extensions** tab.

Open **Settings** and check:

- **Suwayomi** says it is connected (it can take a minute after the first start).
- **Torrents, then Test connection** says connected. (The address `http://transmission:9091` is already correct.)

Your browser may show "Password fields present on an insecure (http://) page". That is expected on plain `http` at home:
anyone on your own network could read the password in transit. Part 4 gives you https.

---

## 4. Reach it safely from anywhere (Tailscale, https)

**Tailscale** is a free private network that links your own devices, so your phone can reach the server from anywhere as
if it were at home, without opening anything to the internet. It also gives Honkura a proper **https** address, which
phones need to install Honkura as an app. The free plan is enough for you and a few friends. Check
<https://tailscale.com/pricing> for the current limits.

1. Make a free account at <https://tailscale.com>.
2. On the server:
   ```bash
   $ curl -fsSL https://tailscale.com/install.sh | sh
   $ sudo tailscale up
   ```
   It prints a login link. Open it on your computer and approve the server.
3. In the Tailscale admin page (<https://login.tailscale.com>), open **DNS** and switch on **HTTPS Certificates**. In the
   **Machines** list, open the server's menu and choose **Disable key expiry**, so it never drops off.
4. On the server:
   ```bash
   $ sudo tailscale serve --bg 8000
   ```
   It prints your address, something like `https://myserver.tailnet-name.ts.net`.
5. Install the Tailscale app on your phone and computer and sign in with the same account. Open that address.
   On a phone, use the browser menu's **Install app** or **Add to Home screen**.

**The cookie setting.** `SECURE_COOKIES=false` (the default) lets you use both the home `http` address and the https
address. `true` allows only https for signing in, which is stricter. Change it in Portainer (**Stacks, honkura, Editor,
Environment variables**) for method A, or in `.env` for method B (then run `docker compose up -d`).

**Friends.** In the Tailscale admin page, open the server's menu and choose **Share**. They make their own free account,
install Tailscale and open your address. Then add their login in Honkura (section 5.1). Tailscale never makes Honkura
reachable by strangers.

---

## 5. Using Honkura

### 5.1 Accounts and settings

**Settings, Your account:**

- **This device's name** is used to keep reading positions apart per device. Give each phone and computer its own name.
- **Show in my library:** switches for **Manga/Comic** and **Books**. Turn one off and your Library shows only the other, with
  no tabs. It only affects your own account. At least one stays on.
- **Change password**, and **Log out**.

**Settings, Accounts (admin):** press **New account** to add someone. In the table each person has switches:

| Switch | Meaning |
|---|---|
| Admin | Can manage everything, including accounts and extensions |
| Download and convert | Can download chapters and convert PDFs to EPUB |
| Add sources | Can add websites to Browse |
| Use torrents | Can use the Torrents tab |
| Active | Turn off to block a login without deleting it |

There are also **Reset password** and **Delete** buttons for each person.

Other Settings cards: **Reader apps (OPDS)** (5.8), **Suwayomi**, **Torrents**, **New chapters** (how often followed series are
checked) and **Backups** (6.2).

### 5.2 The Library

The Library is everything you can read. At the top: a **search** box (titles, authors, tags), **Filters**, a **sort**
choice and **Upload**. Below that are the tabs **All**, **Manga/Comic** and **Books**.

- **Filters** opens a panel. **Unread only** hides what you finished. **Whole server** also shows titles other people added
  that you have not put in your own library. Below those are your **folders** and lists of titles, authors, series, tags,
  formats, languages and publishers. They start collapsed; open one and tap a value to filter. Active filters show as
  chips you can tap to remove.
- **Folders** group titles. Press **+** in the panel to make one. Drag a cover onto a folder on a computer, or use **Add to
  folder** on a title's page on a phone.
- **Upload** accepts **EPUB, PDF, CBZ and CBR** files. Honkura reads the title and author from the file, or looks them up,
  and sorts it into the library. Duplicates are reported, not added twice.
- A badge on a cover is the number of unread chapters. A bar along the bottom shows how far you are through a book.

Tap a cover to open its page.

**A manga or series page** shows the cover, tags and summary, then the chapter list:

- **Start reading / Read chapter N / Read again** opens the right chapter.
- **In library** keeps it in your library (tap again to remove it from yours).
- **Add to folder**, **Edit** (title, author, tags, cover; admin) and **Delete** (admin, deletes for everyone).
- **Follow** checks for new chapters every few hours and downloads them. **Mark read / unread** work per chapter or for all.
- **Download** saves chapters on the server (see 5.5). Chapters not downloaded say "read online".
- **Sources** links the same series on another source as a backup; see 5.5.

**A book page** has the same top buttons, plus **Read**, the available formats to **download**, and **Convert to EPUB** for
PDFs (Calibre, if installed, gives the best result; without it Honkura uses a simpler converter, text only).

### 5.3 Reading

Tap anywhere in the middle of the screen to show or hide the controls. A back arrow is always reachable, and you can
use the keyboard on a computer (arrow keys, space, `Esc` to leave).

**Manga and comics.** Tap the left or right side of the screen to turn pages (swipe also works). The settings sheet
(gear icon) has three tabs:

- **Reading mode:** Default (right to left), left to right, right to left, vertical, long strip and long strip with gaps;
  **rotation** (default, free, portrait, landscape and locked variants); **tap zones** (default, L-shaped, Kindle-ish,
  edge, right and left, disabled, with an invert switch); **page scale**; long-strip side padding. The reading mode and
  rotation are remembered **per series**.
- **General:** background colour (black, gray, white, auto), show page number, fullscreen, keep screen on, animate page
  transitions, and **go to the next chapter automatically**. When a chapter ends you see a short countdown to the next one;
  tap **Stay here** to stop it.
- **Custom filter:** brightness, a colour filter, grayscale and inverted colours.

**Books (EPUB).** Controls: **Contents**, **Search**, full screen and settings. The **Text** tab has page flipping (pages or
scroll), **page layout** (two pages on wide screens, or single page), colour mode (light, sepia, dark), font face, font size,
line spacing, text align and page margins. The bottom slider jumps through the book.

**Novels** use a text reader with the same look: colour mode, font, size, line spacing and text width.

**PDFs** open in a simple page viewer.

Your position is saved a moment after you stop, per account, and sent to the server. Open the same title on another
device and it picks up where you left off.

### 5.4 Adding things: the four ways

1. **Upload** files you already own (5.2).
2. **Extensions** for online manga (5.5).
3. **Websites and torrents** for books (5.6).
4. **Novel plugins** for web novels (5.7).

### 5.5 Manga from online sources (Extensions and Browse)

Honkura ships with **no** sources. You choose and are responsible for what you add. Manga sources come from
**Mihon-style extensions**, run by Suwayomi.

**Set up (admin, once):**

1. Open **Extensions, then Manga extensions, then Repositories**. Paste the index address of an extension repository (the
   same kind of address Mihon uses) and press **Add**.
2. On the **Extensions** tab, search and **Install** the extensions you want.
3. On **Sources in Browse**, switch on the sources (often one per language) that should appear in Browse.

The search box at the top of Extensions filters whichever tab you are on. **Hide 18+** hides adult extensions in the
lists. If an extension breaks, its source shows an amber dot and a warning in Browse after three failures in a row.

**Browse:**

1. Open **Browse**. At the top is a **search box**, then a **source dropdown**, then **Popular / Latest**.
2. Pick a source (or **All sources** to search them all at once; results are grouped by source). The dropdown also lists
   your websites, and **+ Add a website…**.
3. Tap a series to see its preview. Press **Add to library** to keep it.
4. Chapters can be **read online** without downloading anything: the server fetches the pages as you turn them. Use
   **Download** only for chapters you want to keep, or to read when the source is down.
5. **Follow** a series to have new chapters downloaded automatically, and link a second source as a fallback. When a
   download fails, the **Downloads** page offers "Try from <other source>". Honkura never switches by itself.

If you removed an old source, series that were only read online from it have no chapters left to open. Use **Sources, Link
to a source** on the series page and pick it again from one of your extensions.

**Downloads** (main menu) lists what is running, queued, finished or failed, and has the **Import inbox** (5.6).

### 5.6 Books: websites and torrents

Honkura downloads torrents through Transmission and adds the finished book to your library.

**Add a website you get books from (admin or anyone with "Add sources"):** in **Browse**, open the source dropdown and pick
**+ Add a website…**, then enter its address. It appears in the dropdown. Choosing it shows the site inside the page with a
box above it for magnet links. Honkura only remembers the address; it never visits the site itself. Some sites refuse to be
shown inside another page: use **Open in a new tab** there instead.

**Download a book:**

1. Find the book on the site and copy its **magnet link** (right-click, **Copy link address**) or save its `.torrent` file.
2. Open **Torrents** in the main menu. Paste the magnet link into the box and press Enter, or drop the `.torrent` file on
   it. (The box above a website in Browse does the same thing.)
3. The torrent appears in the list with its progress. When it finishes, Honkura matches the book against Open Library
   and adds it to your library. Files it cannot identify wait in the **Import inbox** at the top of **Downloads**, where you
   can name them and import them by hand.

Admins can allow other people with **Use torrents** under Settings, Accounts. **Settings, Torrents** holds the torrent
program's address (already correct), the choice of Transmission or qBittorrent, and two switches: download only the book
files, and remove the torrent after importing (otherwise it keeps seeding). For good speeds, forward port 51413 (TCP and UDP)
on your router. It works without that, only slower. **Only download what you have the right to.**

### 5.7 Novels (plugins)

1. Open **Extensions, then Novel plugins** (admin).
2. Paste the address of a plugin list. Honkura ships none; LNReader's public list is
   `https://raw.githubusercontent.com/LNReader/lnreader-plugins/plugins/v3.0.0/.dist/plugins.min.json`.
3. Install plugins. Each appears in Browse as "<name> (novels)". Browse, read, optionally download chapters, and Honkura
   saves your place. Novels are marked NOVEL in the library.

Plugins are other people's code. Honkura runs them in a locked-down process that can reach only the public internet, not
your home network. Sites that demand a "verify you are human" check will not work, and plugins break when sites change.
In a test, about 9 of 14 random English plugins worked. Pictures in chapters are removed.

### 5.8 Reader apps (OPDS)

Book apps such as **KOReader**, **Moon+ Reader** and **Librera** can browse and download your **books** (not manga). In the app,
add a catalogue with the address shown in **Settings, Reader apps (OPDS)** (it ends in `/opds`) and sign in with your
Honkura user name and password. Use it only on your home network or over Tailscale, because these apps send the password
with every request.

### 5.9 On your phone

Open your https address (part 4) and use the browser menu's **Install app** or **Add to Home screen**. Honkura then opens
like an app, with the menu bar fixed at the bottom. The reading screens hide the menu while you read.

---

## 6. Updating, backups and everyday care

### 6.1 Updating

New versions are numbered `0.0.N`. Each new version is built by GitHub and appears on the
[Actions page](https://github.com/Habbo420/honkura/actions) with a green tick.

**Method A (Portainer):** open **Stacks, honkura, Editor**. Under **Environment variables** change `IMAGE_TAG` to the new
number. Turn on **Re-pull image and redeploy**, then press **Update the stack**. To go back after a bad release, set the old
number and update again. Your data is untouched by either step.

**Method B:**

```bash
$ cd honkura
$ git pull
$ docker compose up -d --build
```

Either way the database upgrades itself when the new version starts, and your library stays.

### 6.2 Backups

Back up these three, and you can rebuild everything else:

- the **`data`** folder: your books, manga and novels;
- the **`db`** folder: accounts, library and reading progress. Honkura also saves a daily copy of the database in
  `data/backups` (14 kept; change it under **Settings, Backups**, which also has **Back up now**);
- the **`suwayomi`** Docker volume, if you use manga extensions (it remembers which series came from which extension).

A RAID array protects you from a dead disk, but not from deleting something by mistake or a damaged database. Copy
`data` and `db` to another disk or machine as well.

**To go back to a database copy:** stop Honkura, then run (Method B; for Method A use the container name `honkura-app-1`):

```bash
$ docker compose stop app
$ docker compose run --rm -u honkura app honkura restore /data/backups/<file name>
$ docker compose start app
```

The replaced database is kept next to it as `honkura.db.before-restore-...`.

### 6.3 Forgot a password

Resetting keeps all your data. Run this on the server and type the new password when asked (8 or more characters):

```bash
$ docker exec -it honkura-app-1 honkura reset-password yourname
```

Method B users can use `docker compose exec -u honkura app honkura reset-password yourname` instead. To see the user names:

```bash
$ docker exec honkura-app-1 python -c "import sqlite3;print([r[0] for r in sqlite3.connect('/db/honkura.db').execute('select username from user')])"
```

An admin can also press **Reset password** next to anyone in Settings, Accounts.

### 6.4 Looking at logs and restarting

- Portainer: **Containers**, click one, then the **Logs** icon.
- Terminal: `docker logs -f honkura-app-1` (Method B: `docker compose logs -f app`).
- Restart one part with `docker restart honkura-app-1`, or all with the **Stacks, honkura, Stop / Start** buttons.
- Everything starts again by itself after the server reboots.

---

## 7. Troubleshooting

| Problem | What to do |
|---|---|
| The page will not open from another device | Check the server's address (`hostname -I`), that you typed `http://` and `:8000`, that you are on the same network, and that `sudo ufw status` allows port 8000 from your network. |
| Portainer page says "timed out for security purposes" | Run `docker restart portainer`, get a new token with `docker logs portainer 2>&1 \| grep -i token`, and create the user within 5 minutes. |
| Stack deploy says `denied` or `unauthorized` | The image is private. The owner must set the package to **Public** (step A4). |
| `port is already allocated` | Another copy of Honkura is running. Stop it (`docker compose down` in the old folder) before starting the stack. |
| Honkura opens but asks you to make a new admin account | The data folder paths are wrong, so it started empty. Fix `HOST_DATA_PATH` and `HOST_DB_PATH` in the stack variables and update the stack. |
| Cannot stay logged in over `http://` | `SECURE_COOKIES=true` is set. Set it to `false`, or use the https address. |
| After logging in you get sent to the login page again | Your browser blocks the cookie. Use the same address each time, and check the cookie setting above. |
| Settings says Suwayomi is not connected | It needs about a minute to start. Check it is running (`docker ps`) and its logs. |
| "Could not reach Transmission" | Check `transmission` is running. The address in Settings, Torrents should be `http://transmission:9091`. |
| "Honkura can't see the downloaded file" | Honkura and Transmission must share the same `data/staging` folder, as in the stack file. Keep both volume lines. |
| A series has no chapters after an update | It was read online from a source you no longer have. Use **Sources, Link to a source** on its page. |
| Novel plugins say "Node.js not found" | Only outside the container. The container image includes it. |
| Out of memory | Remove the `suwayomi` service (it is the biggest part), or add memory. |
| `Permission denied` on `data` or `db` | Honkura repairs folder ownership at start. Restart it and read its logs. |

---

## 8. Removing everything

This deletes your library. Back it up first if you might want it.

**Method A:** in Portainer, **Stacks, honkura, Delete this stack**. Then delete your `data` and `db` folders
(`rm -rf ~/honkura`) and, if you like, remove Portainer: `docker rm -f portainer && docker volume rm portainer_data`.

**Method B:**

```bash
$ cd honkura
$ docker compose down -v      # stops everything and deletes the extension and torrent volumes
$ cd .. && rm -rf honkura     # also deletes data/ and db/: your library
```

---

## 9. Safety and legal notes

- Do **not** open ports 8000, 9443 or 51413 to the internet on your router (51413 is only for torrent speed, see 5.6). Use
  Tailscale for access from outside. Watch for your router quietly opening ports by itself (UPnP): Transmission can ask for
  one.
- Portainer controls everything on the server. Keep its port private and its password long.
- Use long, different passwords for every Honkura account. Plain `http` shows passwords to anyone on your network.
- Honkura ships with **no** sources, indexers or plugin lists. You are responsible for what you add and for downloading only
  what you have the right to.
- Honkura is open source under the [MIT license](../LICENSE).
