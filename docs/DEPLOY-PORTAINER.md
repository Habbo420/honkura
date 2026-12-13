# Updating Honkura from a web page (Portainer and a container registry)

The setup in [SETUP-UBUNTU.md](SETUP-UBUNTU.md) builds Honkura on the server itself and needs SSH for every update.
This page replaces that with a better routine:

1. You change the code on your computer and publish a version (`scripts/release.sh`).
2. GitHub builds the program for you and stores it as an **image**, a finished, numbered copy, in its container registry (ghcr.io).
3. On the server, **Portainer** (a web page for Docker) downloads that exact version. You change one number and press a button. No SSH, no building on the server, and the version you tested is the version that runs.

## Part 1: publishing a version (on your computer)

The repository already has the build in `.github/workflows/image.yml`.

```bash
# raise the version (last digit) in backend/pyproject.toml, backend/honkura/__init__.py and frontend/package.json, commit, then:
scripts/release.sh
```

That pushes a tag such as `v0.0.37`. GitHub then builds the image (about 5 to 10 minutes) and stores it as
`ghcr.io/habbo420/honkura:0.0.37` (and `latest`). Watch it with `gh run watch` or on the repository's **Actions** tab.
The build refuses to run if the tag and the version in the code differ.

To try the image on your own computer before the server gets it:

```bash
docker login ghcr.io -u Habbo420      # the password is a token, see part 2
docker run --rm -p 8000:8000 -v "$PWD/tmp-data:/data" -v "$PWD/tmp-db:/db" ghcr.io/habbo420/honkura:0.0.37
```

## Part 2: letting the server download the image

The repository is private, so the image is private too. The server needs a key to download it.

1. On github.com, go to **Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate new token (classic)**
   (direct link: https://github.com/settings/tokens/new).
2. Name it `honkura-server`, set it to expire in 1 year, and tick only **read:packages**. Generate it and copy it. It is shown once.
3. Keep it somewhere safe. You will paste it into Portainer in part 4.

(If you make the repository and the package public, no token is needed at all. Then skip this part and the registry step.)

## Part 3: installing Portainer (once, on the server)

```bash
docker volume create portainer_data
docker run -d --name portainer --restart=always \
  -p 9443:9443 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v portainer_data:/data \
  portainer/portainer-ce:lts
```

Open `https://<server-address>:9443` from your PC. Your browser warns about the certificate because Portainer made its
own. That is expected, so continue. Create the admin user within 5 minutes of the first start, or Portainer locks itself
and you restart it with `docker restart portainer`.

Keep port 9443 private. Reach it over your home network or Tailscale, never from the internet. Whoever controls Portainer controls the server.

## Part 4: moving Honkura into Portainer (once)

If Honkura is already running from `~/honkura`, stop it first. Your books and database stay on disk:

```bash
cd ~/honkura && docker compose down
```

Then in Portainer:

1. **Registries → Add registry → Custom registry.** Name `ghcr`, URL `ghcr.io`, tick authentication, username `Habbo420`,
   password = the token from part 2.
2. **Stacks → Add stack.** Name it exactly **`honkura`** (this keeps your Suwayomi extensions, which live in a volume named after the stack).
3. Choose **Web editor** and paste the contents of [deploy/stack.yaml](../deploy/stack.yaml).
4. Under **Environment variables** add:

   | Name | Value |
   |---|---|
   | `IMAGE_TAG` | `0.0.37` (the version you published) |
   | `HOST_DATA_PATH` | the full path of your data folder, for example `/home/habbo/honkura/data` |
   | `HOST_DB_PATH` | the full path of your database folder, for example `/home/habbo/honkura/db` |
   | `SECURE_COOKIES` | `false` for plain http, `true` if you only use the https address |

5. Press **Deploy the stack**. Open `http://<server-address>:8000` as before. Your library, accounts and reading progress are all still there.

## Part 5: updating (every time)

1. On your computer: raise the version, commit, run `scripts/release.sh`, and wait for the green tick on GitHub.
2. In Portainer: **Stacks → honkura → Editor**. Change `IMAGE_TAG` to the new version. Switch on **Re-pull image and redeploy**, then press **Update the stack**.

To go back after a bad release, set `IMAGE_TAG` to the previous version and update again. Your data is not touched by either step, and the database upgrades itself on start.

## Notes

- Portainer does not need the `~/honkura` code folder any more. You can keep it for reading, or delete it once the stack works.
- `latest` always points at the newest release, but a numbered tag is safer: you know exactly what is running.
- The old way (`docker compose up -d --build` from a clone) keeps working. Use one way or the other, not both at once, because they would fight over the same ports.
