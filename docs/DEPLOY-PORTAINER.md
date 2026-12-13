# Run Honkura from a web page (Portainer)

This replaces "SSH in, `git pull`, build" with a web page on your server. GitHub builds Honkura for you, and **Portainer**
(a web page for managing Docker) downloads the exact version you choose. To update, you change one number and press a button.

You need: an Ubuntu server with Docker (the [Ubuntu guide](SETUP-UBUNTU.md) installs it), a PC on the same network, and a
published version of Honkura (see "Publishing a version" at the end; version `0.0.36` already exists).

In the examples, `<server>` is your server's address (for example `192.168.1.197`) and `youruser` is the user you log in with over SSH.

---

## Step 1: Let the server download the image (once, in your browser)

GitHub stores the built program in its container registry. It starts out private. Make it public so the server needs no login.
(Honkura's code is public already, so the image holds nothing secret.)

1. Open <https://github.com/users/Habbo420/packages/container/honkura/settings>.
   (If that page says "not found": go to <https://github.com/Habbo420?tab=packages>, click **honkura**, then **Package settings**.)
2. Scroll to **Danger Zone → Change package visibility**, choose **Public**, type `honkura` to confirm, and press the button.

Check it from the server's terminal:

```bash
docker pull ghcr.io/habbo420/honkura:0.0.36
```

It should download layers and end with `Status: Downloaded newer image` (or `Image is up to date`). If it says `denied` or `unauthorized`,
step 1 did not take effect. Check that the visibility says Public.

## Step 2: Install Portainer (once, on the server)

Log in to the server over SSH and run:

```bash
docker volume create portainer_data
docker run -d --name portainer --restart=always \
  -p 9443:9443 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v portainer_data:/data \
  portainer/portainer-ce:lts
```

Check it is running: `docker ps` should list `portainer` with `Up`.

Now, on your PC, open **`https://<server>:9443`** (note the `https`).

- Your browser shows a warning because Portainer made its own certificate. That is normal here. In Firefox press **Advanced → Accept the Risk and Continue**. In Chrome press **Advanced → Proceed to <server>**.
- Create the admin user: choose a username and a password of at least 12 characters, then **Create user**. Do this within 5 minutes of starting Portainer. If you see a "timed out" message instead, run `docker restart portainer` and reload the page.
- On the next screen press **Get Started**. It connects to the server it runs on (called "local").

Keep port 9443 private: open it only from your home network or Tailscale, never from the internet. Whoever controls Portainer controls the server.

## Step 3: Stop the old Honkura and note your data folders (on the server)

Skip this step if Honkura was never started from `~/honkura`.

```bash
cd ~/honkura
docker compose down
docker ps          # honkura, suwayomi and transmission must no longer be listed
echo "$HOME/honkura/data"
echo "$HOME/honkura/db"
```

`docker compose down` stops Honkura but keeps all your books, manga, accounts and reading progress on disk. Write down the two paths
that `echo` printed. They look like `/home/youruser/honkura/data` and `/home/youruser/honkura/db`. You need them in step 4.

Your Suwayomi extensions are kept too, if you name the stack `honkura` in the next step. You can check with
`docker volume ls`: it should list `honkura_suwayomi` and `honkura_transmission`.

## Step 4: Create the Honkura stack in Portainer (once)

1. On your PC, open <https://raw.githubusercontent.com/Habbo420/honkura/main/deploy/stack.yaml>, press **Ctrl+A** then **Ctrl+C** to copy all of it.
2. In Portainer, click **local** on the home page, then **Stacks** in the left menu, then **+ Add stack**.
3. **Name:** type `honkura` (exactly, all lower case).
4. **Build method:** keep **Web editor**, and paste the text you copied into the big box (**Ctrl+V**).
5. Scroll to **Environment variables**, press **Advanced mode**, and paste this, replacing the two paths with the ones from step 3:

   ```
   IMAGE_TAG=0.0.36
   HOST_DATA_PATH=/home/youruser/honkura/data
   HOST_DB_PATH=/home/youruser/honkura/db
   SECURE_COOKIES=false
   ```

   (`SECURE_COOKIES=false` is for opening Honkura over plain http. Use `true` only if you always use the https address.)
6. Press **Deploy the stack** at the bottom.

After a minute the stack list shows `honkura` with a green **running** label. Click it: `app`, `suwayomi` and `transmission` should all be running.

## Step 5: Check that it works

1. Open `http://<server>:8000` and log in with your existing account. Your library and reading progress should be there.
2. In Honkura, open **Settings**: Suwayomi should say connected, and **Torrents → Test connection** should say connected.

**If something is wrong**

| What you see | What it means and what to do |
|---|---|
| The stack deploy fails with `denied` or `unauthorized` | The image is still private. Redo step 1. |
| `port is already allocated` | The old Honkura is still running. Run `docker compose down` in `~/honkura` (step 3). |
| Honkura opens but the library is empty and you must create a new admin account | `HOST_DATA_PATH` or `HOST_DB_PATH` points at the wrong folder, so Honkura started with a fresh one. Fix them under **Stacks → honkura → Editor → Environment variables** and press **Update the stack**. |
| The `app` container keeps restarting | Open **Containers → honkura-app-1 → Logs** (the page icon) and read the last lines. Send them to whoever is helping you. |

## Step 6: Updating (every time)

1. On your computer, a new version is published (see below). Wait for the green tick on GitHub.
2. In Portainer: **Stacks → honkura → Editor**. Under **Environment variables** change `IMAGE_TAG` to the new version, for example `0.0.37`.
3. Turn on **Re-pull image and redeploy**, then press **Update the stack**.

To go back after a bad release, set `IMAGE_TAG` to the previous version and update again. Neither step touches your data, and the database upgrades itself when Honkura starts.

---

## Publishing a version (on your computer, for whoever changes the code)

```bash
# raise the last digit in backend/pyproject.toml, backend/honkura/__init__.py and frontend/package.json, commit, then:
scripts/release.sh
```

This pushes a tag such as `v0.0.37`. GitHub then builds the image (about 5 to 10 minutes) and stores it as
`ghcr.io/habbo420/honkura:0.0.37` (plus `latest`). Follow it with `gh run watch` or on the repository's **Actions** tab.
The build refuses to run if the tag and the version in the code differ.

## Notes

- `~/honkura` (the code folder) is not needed any more, except as the place your `data` and `db` folders live. Do not delete those two folders.
- Use Portainer **or** `docker compose` from the code folder, not both at once: they would fight over the same ports.
- A numbered `IMAGE_TAG` is safer than `latest`, because you know exactly what is running and can go back to it.
- **If you keep the image private** (you skip step 1): create a token at <https://github.com/settings/tokens/new> with only **read:packages** ticked.
  In Portainer open **Registries → Add registry → Custom registry** with URL `ghcr.io`, username `Habbo420` and the token as the password.
  Portainer then logs in for the stack.
