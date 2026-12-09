# Weather Risk Alerts for Job Sites

**Know which job sites will get hit by rain, wind, heat, or a hard freeze this week before your crews load the trucks.**

Enter your job sites by street address. Every morning the tool checks the National Weather Service forecast for each one and tells you which sites have a problem day coming, what the problem is, and when.

![Map of 12 job sites, color-coded by weather risk for the week](docs/map-screenshot.png)

*Live run, December 8, 2026: 12 demo job sites against that day's real NWS forecast. Orange sites have something to plan around (rain over a quarter inch, or lows cold enough to hurt fresh concrete). Green sites are clear all week.*

---

## Who it's for

- **Construction:** concrete pours, crane lifts, roofing, paving, and anything that stops when it rains or blows.
- **Landscaping and irrigation:** planting, sod, grading, and freeze protection.
- **Events:** tents, outdoor stages, and crew heat safety.

If you run more than a handful of sites, checking the weather app for each address every morning gets skipped. This does it for you and only speaks up when something crosses a limit you care about.

## What you get

**1. A map of every site, color-coded for the week.**
Red means a day that will likely stop or delay work. Orange means plan around it. Green means clear. Click a day at the top to see only that day. Click a site for its 7-day breakdown of rain, gusts, and highs and lows.

![One day selected, with a site's 7-day forecast open](docs/map-day-popup.png)

**2. A morning digest in Slack or email.**
One message: "3 sites at risk this week," followed by which sites, which days, and why. Nothing to log into. [See a full sample digest →](docs/sample-digest.md)

<img src="docs/sample-digest-email.png" alt="Sample digest email" width="460">

**3. Your rules, your thresholds.**
It starts with sensible defaults, and you can change any of them, add your own, or switch them off:

| Rule | Default limit | Level | Why it matters |
|---|---|---|---|
| Heavy rain | more than 1 inch in a day | 🔴 Warning | Mud, washouts, pour and paving delays |
| Wet day | more than 0.25 inch | 🟠 Watch | Plan covered work, protect materials |
| High winds | sustained over 30 mph | 🔴 Warning | Crane, lift, and roofing limits |
| Strong gusts | gusts over 40 mph | 🟠 Watch | Secure materials, tents, signage |
| Dangerous heat | heat index over 100°F | 🔴 Warning | Mandatory crew rest, water, and shade |
| Hard freeze | low under 25°F | 🟠 Watch | Protect fresh concrete and irrigation |

Rules can also check *chance of rain*, *high temperature*, and *low temperature*. For example, "warn me if any day is above 90°F" before an asphalt job, or "watch for any rain chance of 60% or more" before an outdoor event.

## Why trust the forecast

- **It's the official U.S. forecast.** Data comes straight from the National Weather Service, the same source many weather apps build on, not a reseller.
- **It's specific to each site.** NWS forecasts cover a grid of roughly 1.5-mile squares, so a site in the hills gets its own forecast, separate from one downtown.
- **It's free to run.** The NWS and U.S. Census address-lookup services cost nothing and need no account. You pay only for wherever you host it, and a small cloud server is enough.
- **It keeps working when NWS has a bad day.** If the weather service is slow or down, the tool uses the last forecast it downloaded and marks it as not current.

## Why I built this

> I built weather-impact tools for defense flight planning. This brings the same idea to job sites.

Getting a forecast is rarely the hard part of weather-impact work. The hard part is turning gridded, hourly, metric data into a decision someone can act on at 6 a.m. That's what this tool does: it splits each forecast period into hours, assigns the hours to each site's local calendar day, converts units, and checks the result against your thresholds.

---

## Getting it running

### Option A: Docker (recommended)

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
cp .env.example .env          # then edit: at least NWS_USER_AGENT with your email
docker compose up -d --build
docker compose exec api python -m app.seed   # optional: load the 12 demo sites
```

Open **http://localhost:8000** for the map, or **http://localhost:8000/docs** for the interactive API. To use a different port, set `PORT=8080` before `docker compose up`.

### Option B: Plain Python (3.11 or newer)

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt      # Windows: .venv\Scripts\pip
.venv/bin/python -m app.seed                        # optional demo sites
.venv/bin/uvicorn app.main:app --reload
```

This uses a local SQLite file, so you don't need a database server.

### Adding your sites

- **On the map:** open *Add a job site* in the right-hand panel and type a street address.
- **Through the API:** send a street address or exact coordinates (useful for a field or lot with no address):

```bash
curl -X POST localhost:8000/api/sites -H "Content-Type: application/json" \
  -d '{"name": "Eastside Parking Deck", "address": "233 S Wacker Dr, Chicago, IL"}'

curl -X POST localhost:8000/api/sites -H "Content-Type: application/json" \
  -d '{"name": "North Field Lot", "latitude": 39.7817, "longitude": -104.8806}'
```

### Turning on the morning digest

In `.env`, set `DIGEST_SEND_TIME=06:30` and `DIGEST_TIMEZONE`, then add either or both of:

- **Slack:** `SLACK_WEBHOOK_URL`. In Slack, create an *Incoming Webhook* for the channel you want and paste its URL here.
- **Email:** `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, and `DIGEST_TO` (comma-separated). Any email provider works: Microsoft 365, Gmail with an app password, Amazon SES, SendGrid.

Restart the app and it sends every morning at that time. To preview or send it by hand:

```bash
python -m app.digest          # print it
python -m app.digest --send   # print and deliver
```

### Hosting it online (AWS)

Any host that runs a Docker container works. The simplest AWS setup:

1. **One small EC2 instance** (t3.small or t4g.small): install Docker, copy the project, and run `docker compose up -d`. Put it behind a domain with HTTPS, using Caddy or an AWS load balancer. The cost is usually $10–20 a month.
2. **Managed setup:** push the image to ECR, run it on **App Runner** or **ECS Fargate**, point `DATABASE_URL` at an **RDS PostgreSQL** instance, and send the digest with **SES**. If you run more than one copy of the app, turn off `DIGEST_SEND_TIME` and trigger `python -m app.digest --send` from an **EventBridge** schedule instead, so the digest goes out only once.

Set `PUBLIC_BASE_URL` to your public address so the digest links to the right map.

---

## For developers

### API

| Method | Path | What it does |
|---|---|---|
| `GET` | `/api/risks?days=7` | Every site's risk level by day, plus `by_day`: the at-risk sites for each date |
| `GET` | `/api/sites/{id}/forecast` | One site's daily forecast values and rule hits |
| `GET` / `POST` | `/api/sites` | List sites; add one by `address` (geocoded) or `latitude`/`longitude` |
| `GET` / `PATCH` / `DELETE` | `/api/sites/{id}` | Read, edit (`active: false` pauses a site), delete |
| `GET` / `POST` | `/api/rules` | List or add risk rules |
| `PATCH` / `DELETE` | `/api/rules/{id}` | Change a threshold, enable or disable a rule, delete it |
| `GET` | `/api/metrics` | Weather values a rule can check |
| `POST` | `/api/geocode` | Look up an address without saving it |
| `GET` | `/api/digest` | Preview the digest (subject, text, HTML) |
| `POST` | `/api/digest/send` | Send the digest now |

Full schemas are at `/docs` (OpenAPI). The shape of a `GET /api/risks` response, abbreviated:

```json
{
  "dates": ["2026-12-08", "2026-12-09", "..."],
  "summary": {"sites_total": 12, "sites_at_risk": 8, "warning": 0, "watch": 8, "clear": 4, "unavailable": 0},
  "by_day": [
    {"date": "2026-12-13", "sites": [
      {"site_id": 10, "name": "Music Row Studio Build", "level": "watch",
       "hits": [{"rule": "Wet day", "metric": "precip_in", "value": 0.87, "operator": ">",
                 "threshold": 0.25, "severity": "watch",
                 "message": "Rainfall 0.87 in (limit > 0.25 in)"}]}
    ]}
  ],
  "sites": [{"id": 10, "name": "...", "level": "watch", "stale": false, "days": [
    {"date": "2026-12-13", "level": "watch", "hits": ["..."],
     "forecast": {"precip_in": 0.87, "precip_chance_pct": 90, "wind_mph": 12, "gust_mph": 24,
                  "temp_max_f": 57, "temp_min_f": 43, "heat_index_f": 57}}]}]
}
```

### How the forecast pipeline works

```
address ──Census geocoder──▶ lat/lon
lat/lon ──NWS /points──────▶ grid cell (e.g. OHX/52,64) + time zone      cached indefinitely
grid cell ──NWS /gridpoints▶ hourly layers: QPF, wind, gust, temp, ...   cached per cell, 60 min
layers ──forecast.summarize▶ one summary per local calendar day
summary ──risk.evaluate────▶ rule hits ▶ /api/risks, map, digest
```

- **Caching by grid point.** NWS serves forecasts per 2.5 km grid cell, so the cache key is the cell, not the site. Ten sites on one campus cost one download. Coordinate-to-cell lookups are cached permanently, since cells don't move.
- **Raw grid data, not the text forecast.** The `/forecast` endpoint gives 12-hour periods with prose ("Rain likely, mainly after 2pm"). The `/gridpoints` data gives numbers: rain totals in mm, wind in km/h, temperature in °C. Those are what a threshold needs.
- **Time handling.** Each value covers an ISO 8601 interval (`2026-12-13T06:00:00+00:00/PT6H`). Intervals are split into hours, and each hour is assigned to the site's local date. A 6-hour rain total that crosses midnight is split between the two days. Rain is summed per day. Wind and heat take the day's maximum, and the low temperature takes the minimum.
- **Being a good NWS client.** Requests send a descriptive `User-Agent` (NWS requirement), round coordinates to 4 decimals (NWS redirects anything finer), retry the occasional 500/503 with backoff, run downloads in parallel, and fall back to a stale copy when NWS is down. Sites outside NWS coverage are shown as "No forecast" instead of failing the whole report.

### Project layout

```
app/
  main.py       FastAPI app and routes
  nws.py        NWS client, point and grid caching, retries, stale fallback
  forecast.py   ISO 8601 interval parsing, unit conversion, daily summaries
  risk.py       rule evaluation, default rules, the /api/risks report
  digest.py     digest text, HTML, and Slack formats; delivery; daily scheduler; CLI
  geocode.py    U.S. Census geocoder
  models.py     sites, rules, nws_points cache, nws_forecasts cache
  seed.py       demo sites
  static/       Leaflet map (plain HTML, CSS, and JS; no build step)
tests/          pytest; every outside service is faked with httpx.MockTransport
```

### Tests

```bash
pytest
```

37 tests cover duration parsing, unit conversion, splitting intervals across midnight, rule thresholds, site and rule CRUD, geocoding success and failure, the by-day report, one download per grid cell, the stale-cache fallback when NWS returns 503s, out-of-coverage sites, digest wording, HTML escaping, Slack delivery, and scheduler timing. They don't need network access.

### Design notes

- **Plain lat/lon columns instead of PostGIS.** Every spatial question here is "which NWS grid cell is this point in?", and NWS answers it. PostGIS would earn its place for features like "sites within 10 miles of this storm polygon", which is a natural next step using NWS alert polygons from `/alerts/active`.
- **Database.** SQLite by default, so you can try it with zero setup. PostgreSQL in Docker, selected by `DATABASE_URL`. Tables are created on startup.

### Ideas for next steps

- Active NWS watches and warnings (`/alerts/active?point=`) shown next to the threshold rules
- Rules that apply only to some sites, such as only sites tagged "concrete" or "events"
- Hour-by-hour work windows: "Is there a dry 6-hour block on Thursday for the pour?"
- SMS alerts through Twilio for warning-level days

---

*Forecast data: [National Weather Service](https://www.weather.gov/documentation/services-web-api). Geocoding: [U.S. Census Bureau](https://geocoding.geo.census.gov/). Map: [Leaflet](https://leafletjs.com/) and © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors.*
