# Weather Risk Alerts for Job Sites

[![tests](https://github.com/ryanphoke/jobsite-weather-risk/actions/workflows/tests.yml/badge.svg)](https://github.com/ryanphoke/jobsite-weather-risk/actions/workflows/tests.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![GDAL 3.11](https://img.shields.io/badge/GDAL-3.11-green)
![PostGIS](https://img.shields.io/badge/PostGIS-16--3.5-336791)

**Know which job sites will get hit by rain, wind, heat, or a hard freeze this week before your crews load the trucks.**

Enter your job sites by street address, or draw the outline of a subdivision or a stretch of highway. Every morning the tool checks the National Weather Service forecast for each one, adds what radar says already fell, checks for active NWS warnings, and looks up whether the site sits in a FEMA flood zone. Then it tells you which sites have a problem day coming, what the problem is, and when.

![A 20-second tour: the color-coded map, a day's view, a site's 7-day breakdown, radar rain, wind gusts, flood zones, an outlined road job, and the email digest](docs/demo.gif)

*Live run, December 9, 2026: 15 demo job sites against that day's real NWS forecast, NOAA radar, and FEMA flood maps. Red sites are in a FEMA flood zone with rain on the way. Orange sites have something to plan around (rain over a quarter inch, or lows cold enough to hurt fresh concrete). Green sites are clear all week.*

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

<a href="docs/sample-digest.md"><img src="docs/sample-digest-email-top.png" alt="Top of a sample digest email: 13 sites at risk this week, flood-zone sites first" width="460"></a>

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
| Saturated ground | more than 1.5 inches of rain *already fell* in the past 3 days | 🟠 Watch | Soft subgrade, standing water, no trenching |

Rules can also check *chance of rain*, *high temperature*, *low temperature*, and *rain in the past 24 hours*. For example, "warn me if any day is above 90°F" before an asphalt job, or "watch for any rain chance of 60% or more" before an outdoor event.

**Rules for the kind of work, not just the weather.** Tag each site with its trade (*concrete*, *paving*, *events*, *crane*) and give a rule the same tag, and it only checks those sites. The demo includes four:

| Rule | Only for sites tagged | Limit |
|---|---|---|
| Too cold to pour | concrete | low under 40°F |
| Too cold to pave | paving | high under 50°F |
| Tent wind limit | events | gusts over 25 mph |
| Crane wind limit | crane | sustained wind over 20 mph |

When two rules flag the same thing on the same day (a 19°F low is both a *hard freeze* and *too cold to pour*), you see it once, under the more serious one.

**4. Official warnings, matched to the site, not the county.**
When NWS issues a Flood Warning, Winter Storm Warning, or Red Flag Warning, it shows on the map and in the digest for the sites inside it. Storm-based warnings are drawn as polygons, and a site is only flagged if it falls inside the polygon, so a tornado warning for one corner of a big county doesn't flag every site in it.

**5. Rain that already fell, measured by radar.**
Forecasts tell you what's coming; the ground remembers what already came. Every hour the tool reads NOAA's radar-and-gauge rainfall estimates (MRMS, 1 km resolution) and records how much fell on each site in the last 24 and 72 hours. A site that took 2 inches over the weekend gets a *Saturated ground* watch even if Monday is dry.

![Radar-estimated rain for the past 72 hours, over the job site map](docs/map-observed-rain.png)

**6. FEMA flood zones, checked for you.**
Each site is checked against FEMA's National Flood Hazard Layer. Sites in the 100-year floodplain are labeled on the map, and any rain watch at those sites is raised to a warning, because the same storm means more there. Zoom in to see the zone boundaries.

![FEMA flood zones around a Houston job site on Buffalo Bayou](docs/map-flood-zones.png)

**7. Sites that aren't a single point.**
A road job, a pipeline, or a 40-acre subdivision can span several forecast cells. Draw its outline (or send it from your GIS) and the tool checks every cell the site touches and reports the worst one: the coldest low, the highest gust, the most rain. Flood zones are checked against the whole outline too, so you hear about it when "part of this site is in the 100-year floodplain."

![A 32-mile highway resurfacing job drawn as a line, with the 3-day rain forecast](docs/map-corridor.png)

**8. Weather maps and files you can take elsewhere.**
Turn on map layers for *rain in the past 72 hours*, *forecast rain for the next 3 days*, or *peak wind gusts this week*. Download the layer as a GeoTIFF, or download your sites with this week's risk as GeoJSON, a GeoPackage, a Shapefile, or a KML that opens in Google Earth.

![Peak wind gusts forecast for the next 7 days](docs/map-peak-gusts.png)

**9. The dry hours, not just the dry days.**
"Thursday: rain likely" doesn't tell a superintendent whether the pour can go at 7 a.m. Each site's popup lists the dry 6-hour windows inside the working day (7 a.m. to 6 p.m.) for every day of the week, or why there aren't any: *rain chance too high*, *gusts too strong*, *too cold*. Through the API you can set the job's own limits, such as an 8-hour window, above 40°F, gusts under 20 mph:

```
GET /api/sites/11/work-windows?hours=8&min_temp_f=40&max_gust_mph=20
```

## Why trust the forecast

- **It's the official U.S. forecast.** Data comes straight from the National Weather Service, the same source many weather apps build on, not a reseller.
- **It's specific to each site.** NWS forecasts cover a grid of roughly 1.5-mile squares, so a site in the hills gets its own forecast, separate from one downtown.
- **It's checked two ways.** The tool can read the forecast from the NWS web API or from the raw national forecast grids NOAA publishes. On the demo sites the two agree within about 1°F and 1 mph. [See the side-by-side comparison →](docs/ndfd-vs-api.md)
- **It's free to run.** NWS, NOAA's radar archive, FEMA's flood maps, and the U.S. Census address lookup cost nothing and need no account. You pay only for wherever you host it, and a small cloud server is enough.
- **It keeps working when NWS has a bad day.** If the weather service is slow or down, the tool uses the last forecast it downloaded and marks it as not current.

## Why I built this

> I built weather-impact tools for defense flight planning. This brings the same idea to job sites.

Getting a forecast is rarely the hard part of weather-impact work. The hard part is turning gridded, hourly, metric data into a decision someone can act on at 6 a.m. That's what this tool does: it reads the same forecast and radar grids the meteorologists use, lines them up with each site's location and outline, splits each forecast period into hours on the site's local calendar, converts units, and checks the result against your thresholds.

---

## Getting it running

### Option A: Docker (recommended)

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
cp .env.example .env          # then edit: at least NWS_USER_AGENT with your email
docker compose up -d --build
docker compose exec api python -m app.seed   # optional: load the 15 demo sites
docker compose exec api python -m app.gis.pipeline   # optional: fill radar rain, flood zones, and map layers now
```

Open **http://localhost:8000** for the map, or **http://localhost:8000/docs** for the interactive API. To use a different port, set `PORT=8080` in `.env`.

The Docker setup includes everything: PostgreSQL with PostGIS, and GDAL for the radar, forecast-grid, and flood-zone features. It refreshes that data every hour on its own (`GIS_REFRESH_MINUTES`). The first radar download takes a minute or two.

### Option B: Plain Python (3.11 or newer)

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt      # Windows: .venv\Scripts\pip
.venv/bin/python -m app.seed                        # optional demo sites
.venv/bin/uvicorn app.main:app --reload
```

This uses a local SQLite file, so you don't need a database server. Forecasts, rules, the map, and the digest all work. The radar, forecast-grid, flood-zone, map-layer, and file-export features need GDAL, which the Docker image includes; without it they switch off and the API says so.

### Adding your sites

- **On the map:** open *Add a job site* in the right-hand panel and type a street address.
- **Through the API:** send a street address, exact coordinates (useful for a field or lot with no address), or a GeoJSON outline (a polygon for a lot or subdivision, a line for a road or pipeline):

```bash
curl -X POST localhost:8000/api/sites -H "Content-Type: application/json" \
  -d '{"name": "Eastside Parking Deck", "address": "233 S Wacker Dr, Chicago, IL"}'

curl -X POST localhost:8000/api/sites -H "Content-Type: application/json" \
  -d '{"name": "North Field Lot", "latitude": 39.7817, "longitude": -104.8806, "tags": ["concrete"]}'

curl -X POST localhost:8000/api/sites -H "Content-Type: application/json" \
  -d '{"name": "FM 1431 Widening", "footprint": {"type": "LineString",
       "coordinates": [[-97.85, 30.52], [-97.80, 30.53], [-97.74, 30.55]]}}'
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

### Hosting it online

Any Linux server that runs Docker works. A 2 GB server is enough (about $5–12 a month).

**One server, ready to go:** `docker-compose.prod.yml` adds automatic HTTPS (Caddy and Let's Encrypt), keeps the database and the app off the public internet, and starts in a read-only demo mode so visitors can look but not change anything. [Step-by-step guide →](docs/deploy.md)

```bash
# on the server, after setting DOMAIN and POSTGRES_PASSWORD in .env
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

**Managed AWS setup:** push the image to ECR, run it on **App Runner** or **ECS Fargate**, point `DATABASE_URL` at **RDS PostgreSQL** (PostGIS is available there as an extension), send the digest with **SES**, and set `PUBLIC_BASE_URL` so digest links point at your address. If you run more than one copy of the app, set `DIGEST_SEND_TIME` empty and `GIS_REFRESH_MINUTES=0`, trigger `python -m app.digest --send` and `python -m app.gis.pipeline` from **EventBridge** schedules so each runs once, and put `DATA_DIR` on shared storage (**EFS**) so every copy serves the same map layers.

---

## For developers

### API

| Method | Path | What it does |
|---|---|---|
| `GET` | `/api/risks?days=7` | Every site's risk level by day, plus `by_day`: the at-risk sites for each date |
| `GET` | `/api/sites/{id}/forecast` | One site's daily forecast values and rule hits |
| `GET` | `/api/sites/{id}/work-windows` | Dry, workable stretches of hours per day: `hours`, `start_hour`, `end_hour`, `max_rain_chance_pct`, `max_gust_mph`, `max_wind_mph`, `min_temp_f`, `max_temp_f` |
| `GET` / `POST` | `/api/sites` | List sites; add one by `address` (geocoded), `latitude`/`longitude`, or a GeoJSON `footprint` |
| `GET` / `PATCH` / `DELETE` | `/api/sites/{id}` | Read, edit (`active: false` pauses a site), delete |
| `GET` / `POST` | `/api/rules` | List or add risk rules; `tags` limits a rule to sites with a matching tag |
| `PATCH` / `DELETE` | `/api/rules/{id}` | Change a threshold, enable or disable a rule, delete it |
| `GET` | `/api/metrics` | Weather values a rule can check |
| `POST` | `/api/geocode` | Look up an address without saving it |
| `GET` | `/api/digest` | Preview the digest (subject, text, HTML) |
| `POST` | `/api/digest/send` | Send the digest now |
| `POST` | `/api/sites/{id}/flood-zone` | Look the site up in FEMA's flood map again |
| `GET` | `/api/alerts` | Active NWS alerts that touch a site, as GeoJSON (polygon alerts, or their forecast-zone outlines) |
| `GET` | `/api/flood-zones` | FEMA flood-zone polygons around each site, as GeoJSON |
| `GET` | `/api/overlays` | Available raster layers: legend, time range, XYZ tile URL, bounds |
| `GET` | `/api/overlays/{name}.tif` | Download a layer as a Cloud Optimized GeoTIFF |
| `GET` | `/api/export/sites.{fmt}` | Sites plus this week's risk as `geojson`, `gpkg`, `kml`, or `shp` (zipped) |
| `GET` | `/api/gis/status` | GDAL version, PostGIS on/off, and when each data step last ran |
| `POST` | `/api/gis/refresh?steps=alerts,flood,ndfd,mrms` | Run the data pipeline in the background |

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

| Step | Input → output | Done by | Cached |
|---|---|---|---|
| 1 | Street address → lat/lon | U.S. Census geocoder | Stored on the site |
| 2 | Lat/lon → NWS grid cell (e.g. `OHX/52,64`) and time zone | NWS `/points` | Indefinitely |
| 3 | Grid cell → hourly layers: rain, wind, gusts, temperature, … | NWS `/gridpoints` | Per cell, 60 minutes |
| 4 | Hourly layers → one summary per local calendar day | `forecast.summarize` | — |
| 5 | Daily summary → rule hits for `/api/risks`, the map, and the digest | `risk.evaluate_day` | — |

- **Caching by grid point.** NWS serves forecasts per 2.5 km grid cell, so the cache key is the cell, not the site. Ten sites on one campus cost one download. Coordinate-to-cell lookups are cached permanently, since cells don't move.
- **Raw grid data, not the text forecast.** The `/forecast` endpoint gives 12-hour periods with prose ("Rain likely, mainly after 2pm"). The `/gridpoints` data gives numbers: rain totals in mm, wind in km/h, temperature in °C. Those are what a threshold needs.
- **Time handling.** Each value covers an ISO 8601 interval (`2026-12-13T06:00:00+00:00/PT6H`). Intervals are split into hours, and each hour is assigned to the site's local date. A 6-hour rain total that crosses midnight is split between the two days. Rain is summed per day. Wind and heat take the day's maximum, and the low temperature takes the minimum.
- **Being a good NWS client.** Requests send a descriptive `User-Agent` (NWS requirement), round coordinates to 4 decimals (NWS redirects anything finer), retry the occasional 500/503 with backoff, run downloads in parallel, and fall back to a stale copy when NWS is down. Sites outside NWS coverage are shown as "No forecast" instead of failing the whole report.

### The GIS pipeline (GDAL, OGR, PostGIS)

The forecast API answers "what will happen at this point?" The GIS side answers the questions it can't: what already fell, what an outlined site covers, which warnings touch it, and what the floodplain looks like. It runs as four steps (`python -m app.gis.pipeline --steps ...`, `POST /api/gis/refresh`, or hourly in Docker):

| Source (all free, no account) | Processing | Result |
|---|---|---|
| **MRMS** radar + gauge rainfall: hourly GRIB2.gz on NOAA's S3, 7000×3500 cells at 0.01° | `/vsis3/` + `/vsigzip/` → `gdal.Translate` (clip, NoData, EPSG:4326) → `BuildVRT` → sum | Rain in the past 24 h and 72 h per site; the *Saturated ground* rule |
| **NDFD** forecast grids: GRIB2 (`qpf`, `pop12`, `wspd`, `wgust`, `temp`, `apt`), 2.5 km Lambert conformal | `/vsis3/` → band valid times → `RasterizeLayer(ALL_TOUCHED)` per site | Daily forecast per site (`FORECAST_SOURCE=ndfd`) |
| MRMS and NDFD grids | COG → `Warp` to EPSG:3857 → `DEMProcessing` color-relief → `gdal2tiles --xyz` | Map layers at `/tiles/{z}/{x}/{y}.png`, plus GeoTIFF downloads |
| **FEMA** National Flood Hazard Layer (ArcGIS REST) | OGR `ESRIJSON` driver → `MakeValid` → intersect with the site | Flood zone per site, and zone polygons for the map |
| **NWS** `/alerts/active` and `/zones` | PostGIS `ST_Intersects` with a GiST index | Active alerts per site |

- **MRMS observed rain.** Hourly multi-sensor (radar + gauge) estimates are read straight out of the gzip on S3 with `/vsigzip//vsis3/...`, clipped if `MRMS_BBOX` is set, and kept for 72 hours. Accumulations are a `BuildVRT(separate=True)` stack summed in NumPy, with no-coverage cells (−3) kept as NoData so a radar gap never reads as "dry". Files are stamped with the *end* of the hour, and Pass 2 lands about 2 hours late; both are handled.
- **NDFD forecast grids.** The same NWS forecast as the API, as GRIB2 on a 2.5 km Lambert conformal grid on a 6,371,200 m sphere. Each band's `GRIB_VALID_TIME` is read and turned into an interval: accumulations end at their valid time, and instantaneous values last until the next band. GDAL reports temperatures in °C. Site lon/lat are placed on the grid's own spherical datum, the way NWS builds the grid, rather than letting PROJ guess a transformation to an unnamed datum. Outlined sites are rasterized onto the grid with `ALL_TOUCHED`, so the 32-mile road job reads all 22 cells it crosses. NDFD rain (QPF) only covers 3 days, so days 4–7 continue with the API's rain. [Cross-check against the API →](docs/ndfd-vs-api.md)
- **Map layers.** Each grid is written as a Cloud Optimized GeoTIFF (DEFLATE, internal overviews), warped to Web Mercator, colored with `gdaldem color-relief` (with transparency below the first threshold), and cut into XYZ tiles with `gdal2tiles`. Leaflet shows them in their own pane under the markers. Tile sets are swapped in atomically so the map never shows a half-written layer.
- **FEMA flood zones.** The National Flood Hazard Layer is queried through its ArcGIS REST endpoint and read with OGR's `ESRIJSON` driver. Point sites are tested with a 30 m tolerance; outlined sites are tested with their outline. The highest-risk zone touching the site wins (V/VE > A-zones > shaded X > X), and the clipped polygons are kept for the map. FEMA resets rapid connections, so requests retry with backoff and pause between sites.
- **NWS alerts.** Alerts with a polygon (storm-based warnings) are matched only by geometry. Alerts without one are matched by the site's forecast zone or county code, which come from `/points`. In Docker the polygons live in a PostGIS `geometry(Geometry, 4326)` column with a GiST index, and matching is one `ST_Intersects` join against each site's outline or point. Without PostGIS, the same test runs in Python. The map draws zone-based alerts using the zone outlines from `/zones`.
- **Outlines.** `footprint` accepts GeoJSON Polygon, MultiPolygon, LineString, or MultiLineString. It is repaired with `MakeValid`, limited to 2,500 km² and 500 km, and given a representative point (line midpoint or `PointOnSurface`) for the API lookup. Metric work (buffers, length) happens in EPSG:5070 (CONUS Albers).
- **Exports.** OGR writes to `/vsimem/` and the bytes are streamed back: GeoJSON, GeoPackage, KML (with a readable description per site), and a zipped Shapefile (points only, since the format can't mix geometry types).

### Project layout

```
app/
  main.py       FastAPI app and routes
  nws.py        NWS client, point and grid caching, retries, stale fallback
  forecast.py   ISO 8601 interval parsing, unit conversion, daily summaries
  risk.py       rule evaluation, tag-scoped rules, the /api/risks report
  windows.py    hour-by-hour work windows
  digest.py     digest text, HTML, and Slack formats; delivery; daily scheduler; CLI
  geocode.py    U.S. Census geocoder
  models.py     sites, rules, nws_points cache, nws_forecasts cache
  seed.py       demo sites
  gis/
    __init__.py   GDAL detection and configuration (S3 without credentials, timeouts, retries)
    geo.py        OGR/OSR helpers: reprojection, outlines, validation, intersection
    raster.py     zonal statistics, COG writing, color-relief tiles
    mrms.py       MRMS archive: incremental download and accumulations
    ndfd.py       NDFD archive: sync, band timing, per-site sampling
    flood.py      FEMA flood-zone lookup (OGR ESRIJSON)
    alerts.py     NWS alerts, PostGIS spatial join, zone outlines
    overlays.py   map layers and their color ramps
    export.py     GeoJSON / GeoPackage / KML / Shapefile export
    pipeline.py   the four refresh steps, scheduler, CLI
    compare.py    NDFD vs API cross-check CLI
  static/       Leaflet map (plain HTML, CSS, and JS; no build step)
docker/         PostGIS init script (creates the test database)
tests/          pytest; every outside service is faked with httpx.MockTransport
```

### Tests

```bash
docker compose --profile test run --rm test   # everything, with GDAL and a real PostGIS database
pytest                                        # without GDAL: the core suite; GIS tests are skipped
```

The core tests cover duration parsing, unit conversion, splitting intervals across midnight, rule thresholds, site and rule CRUD, geocoding, the by-day report, one download per grid cell, the stale-cache fallback when NWS returns 503s, out-of-coverage sites, alert matching (including a regression test that a county-wide river warning does not flag a site outside its polygon), outlines, tag-scoped rules, work windows (afternoon rain, cold mornings, gusts, hours already past), read-only demo mode, digest wording, Slack delivery, and scheduler timing.

GitHub Actions runs both suites on every push and pull request: the full one in the GDAL image against PostGIS (failing if any GIS test is skipped), and the core one on plain Python 3.11 and 3.13.

The GIS tests build real GRIB2 and GeoTIFF files on the actual NDFD and MRMS grids, then check the band timing, unit handling, sampling at the right cell, worst-cell selection over an outline, accumulations across a radar gap, COG and tile output, FEMA zone ranking against a recorded NFHL response, every export format, and the PostGIS join. None of them need network access.

### Design notes

- **PostGIS where it pays off.** The spatial question that changes every few minutes, "which sites are inside an active warning polygon?", runs in PostGIS with a GiST index. Site locations stay as plain lat/lon plus GeoJSON outlines, so the same code runs on SQLite with a Python fallback.
- **Database.** SQLite by default, so you can try it with zero setup. PostgreSQL + PostGIS in Docker, selected by `DATABASE_URL`. Tables, new columns, and the PostGIS extension are set up on startup.
- **GDAL is optional at runtime.** The core service imports nothing from GDAL. GIS endpoints return 503 with an explanation when it is missing, and `/api/gis/status` reports what's available.

### Ideas for next steps

- SMS alerts through Twilio for warning-level days
- Work windows in the morning digest ("Best pour window this week: Thu 7 a.m.–6 p.m.")
- Logins and per-user site lists, so the public demo can be writable

---

Released under the [MIT License](LICENSE).

*Forecast data: [National Weather Service](https://www.weather.gov/documentation/services-web-api) and [NDFD on AWS](https://registry.opendata.aws/noaa-ndfd/). Observed rain: [NOAA MRMS on AWS](https://registry.opendata.aws/noaa-mrms-pds/). Flood zones: [FEMA National Flood Hazard Layer](https://www.fema.gov/flood-maps/national-flood-hazard-layer). Geocoding: [U.S. Census Bureau](https://geocoding.geo.census.gov/). Map: [Leaflet](https://leafletjs.com/) and © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors.*
