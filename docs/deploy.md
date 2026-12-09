# Putting the demo online

This sets up a public, read-only demo at your own domain, with HTTPS, on one small Linux server.
It takes about 20 minutes. Visitors can view the map, the layers, the API docs, and the downloads,
but they can't add, change, or delete anything, or send digests.

What runs on the server:

| Container | Purpose |
|---|---|
| `caddy` | HTTPS on ports 80/443. Gets and renews the certificate automatically. |
| `api` | The app, plus the hourly refresh of radar rain, forecast grids, alerts, and flood zones |
| `db` | PostgreSQL + PostGIS. Not reachable from the internet. |

## 1. Pick a server

Any Linux VPS with Docker works. Sizing, measured on the 15 demo sites:

| | Minimum | Why |
|---|---|---|
| Memory | 2 GB | The hourly refresh peaks at about 750 MB, plus about 250 MB for the app and database |
| Disk | 25 GB | About 550 MB of weather data, plus Docker images (about 2 GB) |
| CPU | 1–2 vCPU | A refresh takes 1–2 minutes |

Any of these fit: Hetzner CX22 (about €5/month), DigitalOcean 2 GB ($12), AWS Lightsail 2 GB ($12), or an EC2 t4g.small.
Pick a region in the US: NOAA's data is in AWS us-east-1.

The refresh downloads roughly 250 MB of forecast grids an hour when NOAA updates them. Inbound traffic is
free on all of the providers above.

## 2. Point a domain at it

Create a DNS **A record** (for example `weather-demo.yourdomain.com`) pointing at the server's public IP address.
Wait until `ping weather-demo.yourdomain.com` shows that address before step 4. Caddy needs it to get a certificate.

## 3. Install Docker and copy the project

On the server (Ubuntu 24.04 shown):

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER && newgrp docker

sudo ufw allow OpenSSH && sudo ufw allow 80 && sudo ufw allow 443/tcp && sudo ufw allow 443/udp && sudo ufw --force enable

git clone https://github.com/<you>/jobsite-weather-risk.git
cd jobsite-weather-risk
cp .env.example .env
```

Edit `.env` and set at least:

```bash
DOMAIN=weather-demo.yourdomain.com
POSTGRES_PASSWORD=<a long random string>     # e.g. from: openssl rand -hex 24
NWS_USER_AGENT="JobSiteRiskAPI/1.0 (you@yourdomain.com)"
COMPANY_NAME="Summit Ridge Builders"
```

Leave `PUBLIC_BASE_URL` alone: the production file sets it to `https://$DOMAIN`.

## 4. Start it

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec api python -m app.seed
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec api python -m app.gis.pipeline
```

The last command fills radar rain, forecast grids, flood zones, and map layers right away (2–3 minutes the
first time). After that the app refreshes them every hour on its own.

To save typing, put the two `-f` files in `.env` once:

```bash
echo 'COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml' >> .env
docker compose ps        # now uses both files
```

## 5. Check it

- `https://weather-demo.yourdomain.com` shows the map with a padlock, and `http://` redirects to it.
- `https://weather-demo.yourdomain.com/health` says `"read_only": true`.
- *Weather data and downloads* in the side panel shows each data step as updated.
- The *Add a job site* form is replaced by a note that the demo is read-only.

## Updating

```bash
git pull
docker compose up -d --build
```

The database, weather data, and certificates live in Docker volumes and are kept across updates.

## Backups

Only the database matters: the weather data rebuilds itself on the next refresh.

```bash
docker compose exec -T db pg_dump -U risk risk | gzip > backup-$(date +%F).sql.gz
```

## Things to know

- **Read-only is the default in production.** `READ_ONLY=false` makes the site writable, but the app has
  **no login**: anyone who finds the URL could then add or delete sites and send digests. Keep it read-only
  on the public internet, or put it behind a login (for example Caddy `basic_auth`, or Cloudflare Access)
  before turning it off.
- **The database password is set the first time the database starts.** If you change `POSTGRES_PASSWORD`
  later, change it inside Postgres too (`ALTER USER risk PASSWORD '...'`), or start over with
  `docker compose down -v` (this deletes the data).
- **Digests:** leave `DIGEST_SEND_TIME` empty on the demo unless you want it to email or Slack someone every morning.
- **Smaller downloads:** if your sites are all in one region, set `MRMS_BBOX=minlon,minlat,maxlon,maxlat`
  to store radar rain for that area only.
- **Logs:** `docker compose logs -f api` shows each refresh step and how long it took.
