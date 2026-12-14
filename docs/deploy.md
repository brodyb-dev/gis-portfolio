# Deploying Gateway Atlas to a server

This runbook puts the whole site on one rented Linux server (a VPS) with Docker Compose. It is
written for someone new to Docker and to servers. Every command is shown in full; nothing
needs to be typed from memory.

## The idea in one picture

```
 visitor ──► Cloudflare (free CDN, caches /tiles) ──► your VPS
                                                       │
                                                       └─ Caddy  :80/:443   the only open door
                                                            ├─ /          web/dist  (the React site)
                                                            ├─ /tiles/*   pg_tileserv ─┐
                                                            └─ /api/*     FastAPI ─────┴─► PostgreSQL + PostGIS + pgRouting
```

Each box on the right is a **container**: a small, isolated Linux program with everything it
needs bundled in. `deploy/docker-compose.yml` lists the four containers and how they connect.
Docker Compose starts and stops them together. Only Caddy accepts connections from the internet;
the database has no public port at all.

The files involved:

| File | What it does |
|---|---|
| `deploy/docker-compose.yml` | The four services, their settings and memory limits (about 3.5 GB in total, for a 4 GB server) |
| `deploy/Caddyfile` | Caddy's routes, compression, cache headers and automatic HTTPS |
| `deploy/api.Dockerfile`, `deploy/api-requirements.txt` | How the API container is built from `api/` |
| `deploy/pg_tileserv.toml` | Tile server settings for the server |
| `deploy/db/restore.sh` | Loads the database dump and creates the read-only web roles |
| `deploy/.env.example` | The settings you fill in (domain and passwords); copy it to `deploy/.env` |
| `scripts/dump-db.ps1` | Makes the database dump on your Windows machine |
| `scripts/m5_verify.py --base-url ...` | Checks the live site |

**Versions on the server.** They match the Windows machine's majors, so the dump loads directly.

| Part | Windows machine | Server (Docker image) |
|---|---|---|
| PostgreSQL / PostGIS / pgRouting | 18.6 / 3.6.2 / 4.0.1 | 18.3 / 3.6.3 / 4.0.1 (`pgrouting/pgrouting:18-3.6-4.0.1`) |
| pg_tileserv | snapshot of 2025-12-11 | 2025-01-31 build (`pramsey/pg_tileserv:20250131`, the newest dated image) |
| Caddy | (not used) | 2.11 (`caddy:2.11-alpine`) |
| Python (API) | 3.11.9 | 3.11 (`python:3.11-slim-bookworm`), same package versions |

## Part 1. Prepare on your Windows machine

Do this whenever the data or the website changes.

The PowerShell commands below use `$repo` for the folder you cloned the repo into. Set it once
per PowerShell window, for example `$repo = 'C:\code\gis-portfolio'`.

1. **Make sure no ETL run is in progress**, so the dump isn't taken halfway through a rebuild.
   (Grants don't matter here: the server applies `db\serving\01_web_roles.sql` itself.)

2. **Build the website.** This writes the finished site to `web\dist\`.
   ```powershell
   cd $repo\web
   npm run build
   ```

3. **Dump the database.** This writes `data\dumps\stl_gis.dump` (about 230 MB, under a minute),
   plus `stl_gis.txt` (versions, size, date) and `stl_gis.dump.sha256` (to check the copy later).
   Add `-Force` to replace an existing dump.
   ```powershell
   cd $repo
   powershell -ExecutionPolicy Bypass -File scripts\dump-db.ps1
   ```
   The dump holds only the schemas the site reads (`core`, `net`, `analysis`, `qc`, `basemap`).
   The `raw` source tables stay on your machine.

Both `web\dist\` and `data\` are git-ignored, so you copy them to the server by hand (Part 4).

## Part 2. Test it on your own machine first (Docker Desktop)

This is the same stack the server will run, on your laptop, for free. It catches mistakes
before you pay for anything, and it is where you measure memory use.

1. **Install Docker Desktop** from <https://www.docker.com/products/docker-desktop/>. Accept the
   WSL 2 option when asked, restart if it asks, then start Docker Desktop and wait until it says
   it is running. Check it in a new PowerShell window:
   ```powershell
   docker version
   docker compose version
   ```

2. **Create the settings file.** Copy the template, then edit `deploy\.env`:
   ```powershell
   cd $repo\deploy
   Copy-Item .env.example .env
   notepad .env
   ```
   Set `DOMAIN=http://localhost` (plain HTTP, no certificate warning) and make three passwords.
   This prints one each time you run it:
   ```powershell
   ..\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(24))"
   ```

3. **Check the configuration** before starting anything. The first command prints the full
   configuration with your settings filled in (it shows the passwords, so don't paste its output
   anywhere). The second asks Caddy itself to check the Caddyfile (`--no-deps` runs Caddy
   alone, without starting the other services).
   ```powershell
   docker compose config
   docker compose run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
   ```

4. **Start the stack.** `--build` builds the API image the first time; `-d` runs everything in
   the background. The first run downloads the images (a few minutes).
   ```powershell
   docker compose up -d --build
   docker compose ps
   ```
   The `tiles` service may restart a few times until step 5 finishes; that is expected.

5. **Load the database**, then restart the two services that read it:
   ```powershell
   docker compose exec db bash /restore/restore.sh
   docker compose restart tiles api
   ```
   It ends with the versions, the number of published tables `tiles_reader` can read and the
   database size.

6. **Look at it.** Open <http://localhost/flood> (a deep link, to prove the fallback to
   `index.html` works) and click around every page. Try an isochrone on the Transit Access page.

7. **Run the serving check** against it. The report goes to `docs\serving-check-live.md`.
   ```powershell
   cd $repo
   .venv\Scripts\python scripts\m5_verify.py --base-url http://localhost
   ```

8. **Measure.** While the check runs, or while you pan the maps:
   ```powershell
   docker stats --no-stream
   ```
   `MEM USAGE / LIMIT` shows each container against its limit. To see drive-isochrone times on
   a 2-CPU server, set Docker Desktop → Settings → Resources → CPU limit to 2, restart Docker
   Desktop, `docker compose restart api` (to clear its cache) and run step 7 again.

9. **Stop it** when you're done:
   ```powershell
   cd $repo\deploy
   docker compose down
   ```
   `down` keeps the database in its Docker volume for next time. `docker compose down -v` would
   **delete** the database volume and the certificates; only use it to start completely fresh.

## Part 3. Rent the server

Pick a provider (for example Hetzner or DigitalOcean; check current prices on their pages) and create a server with:

- **Ubuntu 24.04 LTS**
- **4 GB RAM, 2 vCPUs, 40 GB disk or more** (the restored database is about 1.6 GB; images and
  logs add a few GB)
- **An SSH key** for login instead of a password. Make one on Windows if you don't have one,
  and paste the contents of the `.pub` file into the provider's "SSH keys" box:
  ```powershell
  ssh-keygen -t ed25519
  Get-Content $HOME\.ssh\id_ed25519.pub
  ```
- **A firewall** (the provider's firewall settings) that allows inbound TCP 22 (SSH), TCP 80,
  TCP 443 and UDP 443, and nothing else.

Note the server's public IP address. Log in from PowerShell (the first login is as `root`):
```powershell
ssh root@YOUR.SERVER.IP
```

On the server, make a normal user for day-to-day work, add some swap space (a safety margin if
memory runs short), and apply updates:
```bash
adduser brody                      # pick a password when asked
usermod -aG sudo brody
cp -r ~/.ssh /home/brody/ && chown -R brody:brody /home/brody/.ssh   # your SSH key works for the new user
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
apt update && apt -y upgrade
```
Log out (`exit`) and back in as the new user: `ssh brody@YOUR.SERVER.IP`.

**Install Docker.** Follow Docker's own page for Ubuntu
(<https://docs.docker.com/engine/install/ubuntu/>, "Install using the apt repository"). Then let
your user run Docker without `sudo`, log out and back in, and check:
```bash
sudo usermod -aG docker $USER
exit
# log back in, then:
docker version
docker compose version
```

## Part 4. Put the site on the server

1. **Get the code** (the repository is public):
   ```bash
   git clone https://github.com/brodyb-dev/gis-portfolio.git
   mkdir -p ~/gis-portfolio/data/dumps ~/gis-portfolio/web/dist
   ```

2. **Copy the dump and the build** from Windows. Run these in PowerShell on your laptop:
   ```powershell
   cd $repo
   scp data\dumps\stl_gis.dump data\dumps\stl_gis.dump.sha256 data\dumps\stl_gis.txt brody@YOUR.SERVER.IP:~/gis-portfolio/data/dumps/
   scp -r web\dist brody@YOUR.SERVER.IP:~/gis-portfolio/web/
   ```
   The second line copies the `dist` folder itself into `web/`, so its files land in
   `~/gis-portfolio/web/dist/`. (PowerShell doesn't expand `web\dist\*` for scp, so don't use a `*`.)
   Back on the server, check that the dump arrived intact. It should print `stl_gis.dump: OK`:
   ```bash
   cd ~/gis-portfolio/data/dumps && sha256sum -c stl_gis.dump.sha256
   ```

3. **Create the server's settings file.** Use new passwords, not the ones from your laptop:
   ```bash
   cd ~/gis-portfolio/deploy
   cp .env.example .env
   chmod 600 .env                     # only your user can read it
   openssl rand -hex 24               # run three times, one password each
   nano .env                          # Ctrl+O to save, Ctrl+X to quit
   ```
   Set `DOMAIN` to the full host name you'll use, for example `DOMAIN=atlas.example.com`
   (no `https://`, no trailing slash).

## Part 5. Point the domain at the server (Cloudflare)

1. Buy the domain from any registrar. Add it to a free Cloudflare account ("Add a site") and,
   at the registrar, change the domain's nameservers to the two Cloudflare gives you. This can
   take from minutes to a few hours.
2. In Cloudflare → DNS, add an **A record**: name `@` (or a subdomain such as `atlas`), value
   = the server IP. **Set it to "DNS only" (gray cloud) for now.** Caddy must reach Let's
   Encrypt directly the first time it asks for a certificate.

## Part 6. Start it

On the server:
```bash
cd ~/gis-portfolio/deploy
docker compose up -d --build
docker compose exec db bash /restore/restore.sh
docker compose restart tiles api
docker compose ps
docker compose logs caddy | grep -i certificate
```
`docker compose ps` should list all four services as running (`db` and `api` as "healthy").
The Caddy log should mention "certificate obtained successfully". Open `https://YOUR-DOMAIN/flood`.

The services restart on their own after a crash or a server reboot (`restart: unless-stopped`).

## Part 7. Turn on Cloudflare

1. **DNS:** switch the A record to **Proxied** (orange cloud).
2. **SSL/TLS → Overview:** set the encryption mode to **Full (strict)**. Caddy has a real
   certificate, so Cloudflare can check it. (Flexible would cause a redirect loop.)
3. **Leave "Always Use HTTPS" off.** Caddy already redirects HTTP to HTTPS, and leaving plain
   HTTP reachable keeps Caddy's certificate renewals simple.
4. **Cache the tiles:** Caching → Cache Rules → Create rule.
   - Name: `Vector tiles`
   - When incoming requests match: **URI Path** **starts with** `/tiles/`
   - Cache eligibility: **Eligible for cache**
   - Edge TTL: **Use cache-control header if present** (Caddy sends `s-maxage=604800`, one week)
   - Browser TTL: **Respect origin** (`max-age=86400`, one day)
   - Deploy.

   Cloudflare doesn't cache `.pbf` files without this rule. The API (`/api/*`) is left uncached
   on purpose: isochrones depend on where you click.

## Part 8. Check the live site

From Windows:
```powershell
cd $repo
.venv\Scripts\python scripts\m5_verify.py --base-url https://YOUR-DOMAIN
```
It writes `docs\serving-check-live.md`. On the server it checks the same tiles, statistics and
isochrones as the local check, plus three server-only things: tiles carry the long cache header,
the deep link `/flood` serves the site, and the API docs load under `/api`. Run it twice: on the
second run the tile check should show `Cloudflare: HIT`. For uncached isochrone times, run
`docker compose restart api` on the server first (the API caches answers).

Two checks the script can't do from outside:

- **The database port is closed.** It should print `TcpTestSucceeded : False`:
  ```powershell
  Test-NetConnection YOUR.SERVER.IP -Port 5432
  ```
- **The web roles are read-only.** The local check does this; on the server, run:
  ```bash
  docker compose exec db psql -U postgres -d stl_gis -c "SELECT has_table_privilege('tiles_reader','core.buildings','INSERT') AS tiles_insert, has_table_privilege('api_reader','core.study_boundary','DELETE') AS api_delete, has_schema_privilege('api_reader','public','CREATE') AS api_create"
  ```
  All three columns should be `f` (false). (The `raw` schema isn't on the server at all.)

## Updating the site later

| What changed | What to do |
|---|---|
| Website (React) | `npm run build`, then on the server `rm -rf ~/gis-portfolio/web/dist/*`, copy `web\dist` again with the second `scp` line in Part 4 step 2, then `docker compose restart caddy` |
| Data (ETL rerun) | `scripts\dump-db.ps1 -Force`, copy the three dump files, then `docker compose exec db bash /restore/restore.sh` and `docker compose restart tiles api`. Then Cloudflare → Caching → Configuration → **Purge Everything**, or old tiles stay cached for up to a week |
| API code | `git pull` on the server, then `docker compose up -d --build api` |
| Deploy files (Caddyfile, compose) | `git pull`, then `docker compose up -d` (Compose restarts what changed; a Caddyfile change needs `docker compose restart caddy`) |

The dump on your laptop is also your backup: the server can always be rebuilt from it with
Parts 4 and 6.

## When something goes wrong

- **See what's running and why something stopped:** `docker compose ps`, then
  `docker compose logs --tail 50 SERVICE` (`db`, `tiles`, `api` or `caddy`).
- **The site loads but maps are blank:** `docker compose logs tiles`. If it can't log in, the
  roles weren't created: run `restore.sh` again. Passwords must be letters, digits, `-` and `_`
  only (the tile server's password sits inside a URL).
- **"502 Bad Gateway":** Caddy can't reach `tiles` or `api`; check those two logs.
- **Certificate errors right after setup:** the DNS record was proxied (orange) before Caddy got
  its first certificate. Set it to DNS only, run `docker compose restart caddy`, wait for
  "certificate obtained", then proxy again.
- **Out of memory:** `docker stats --no-stream`. Each container stops at its `mem_limit` in
  `docker-compose.yml`; raise the one that hits its limit if the server has room.
- **Start the database completely fresh:** `docker compose down`, then
  `docker volume rm gateway-atlas_pgdata` (this deletes the server's database), then Part 6.
