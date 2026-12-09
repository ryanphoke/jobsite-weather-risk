"""FastAPI application: job sites, risk rules, risk report, digest, and the map."""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Iterator

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import __version__
from app.config import Settings, get_settings
from app.db import has_postgis, init_db, make_engine
from app.digest import DigestScheduler, build_digest, run_digest
from app.geocode import AddressNotFound, GeocodeError, geocode_address
from app.gis import GDAL_VERSION, HAS_GDAL, GISUnavailable, configure_gdal, geo
from app.gis.overlays import OVERLAYS, list_overlays, overlay_dir, tiles_dir
from app.gis.pipeline import STEPS, GisScheduler, run_refresh
from app.models import AppMeta, ForecastCache, RiskRule, Site, SiteRainfall
from app.nws import NWSClient, SiteForecast
from app.windows import WindowCriteria, find_windows
from app.risk import METRICS, build_risk_report, rule_to_dict, seed_default_rules, site_forecasts
from app.schemas import (
    DigestOut,
    GeocodeOut,
    GeocodeRequest,
    RuleCreate,
    RuleUpdate,
    SiteCreate,
    SiteOut,
    SiteUpdate,
)

STATIC_DIR = Path(__file__).parent / "static"
log = logging.getLogger(__name__)


# -- Dependencies -------------------------------------------------------------

def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def get_http(request: Request) -> httpx.Client:
    return request.app.state.http


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_nws(
    db: Session = Depends(get_db),
    http: httpx.Client = Depends(get_http),
    settings: Settings = Depends(get_app_settings),
) -> NWSClient:
    return NWSClient(db, http, settings)


def _geocode(address: str, http: httpx.Client):
    try:
        return geocode_address(address, http)
    except AddressNotFound as exc:
        raise HTTPException(422, str(exc)) from exc
    except GeocodeError as exc:
        raise HTTPException(502, str(exc)) from exc


def _get_site(db: Session, site_id: int) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise HTTPException(404, "Site not found")
    return site


def _get_rule(db: Session, rule_id: int) -> RiskRule:
    rule = db.get(RiskRule, rule_id)
    if rule is None:
        raise HTTPException(404, "Rule not found")
    return rule


DaysParam = Query(7, ge=1, le=7, description="How many days ahead to check (NWS forecasts run 7 days)")

# -- Sites ----------------------------------------------------------------------

sites = APIRouter(prefix="/api/sites", tags=["sites"])


@sites.get("", response_model=list[SiteOut])
def list_sites(include_inactive: bool = False, db: Session = Depends(get_db)):
    query = select(Site).order_by(Site.name)
    if not include_inactive:
        query = query.where(Site.active)
    return db.scalars(query).all()


@sites.post("", response_model=SiteOut, status_code=201)
def create_site(body: SiteCreate, db: Session = Depends(get_db), http: httpx.Client = Depends(get_http)):
    address, lat, lon = body.address, body.latitude, body.longitude
    if lat is None and address:
        match = _geocode(address, http)
        address, lat, lon = match.matched_address, match.latitude, match.longitude
    elif lat is None:
        # Outline only: pin the site at a point guaranteed to be on it.
        lat, lon = geo.representative_point(body.footprint)
    site = Site(
        name=body.name, address=address, latitude=lat, longitude=lon, notes=body.notes,
        footprint=body.footprint, tags=body.tags,
    )
    db.add(site)
    db.commit()
    return site


@sites.get("/{site_id}", response_model=SiteOut)
def get_site(site_id: int, db: Session = Depends(get_db)):
    return _get_site(db, site_id)


@sites.patch("/{site_id}", response_model=SiteOut)
def update_site(
    site_id: int, body: SiteUpdate, db: Session = Depends(get_db), http: httpx.Client = Depends(get_http)
):
    site = _get_site(db, site_id)
    changes = body.model_dump(exclude_unset=True)
    if "address" in changes and body.address and body.latitude is None:
        match = _geocode(body.address, http)
        changes.update(address=match.matched_address, latitude=match.latitude, longitude=match.longitude)
    moved = any(k in changes for k in ("latitude", "longitude", "footprint"))
    for key, value in changes.items():
        if value is not None or key in {"notes", "address", "footprint"}:
            setattr(site, key, value)
    if moved:
        # Location-derived results are now wrong: recompute on the next refresh.
        site.flood_checked_at = None
        db.execute(delete(SiteRainfall).where(SiteRainfall.site_id == site.id))
        db.execute(delete(ForecastCache).where(ForecastCache.grid_key == f"ndfd/site/{site.id}"))
    db.commit()
    return site


@sites.delete("/{site_id}", status_code=204)
def delete_site(site_id: int, db: Session = Depends(get_db)):
    db.delete(_get_site(db, site_id))
    db.execute(delete(SiteRainfall).where(SiteRainfall.site_id == site_id))
    db.execute(delete(ForecastCache).where(ForecastCache.grid_key == f"ndfd/site/{site_id}"))
    db.commit()
    return Response(status_code=204)


@sites.post("/{site_id}/flood-zone", tags=["gis"])
def check_flood_zone(site_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)):
    """Look up the site's FEMA flood zone now (NFHL via OGR)."""
    from app.db import utcnow
    from app.gis.flood import lookup_flood_zone

    site = _get_site(db, site_id)
    _need_gdal()
    configure_gdal(settings)
    try:
        result = lookup_flood_zone(site, settings)
    except Exception as exc:
        raise HTTPException(502, f"FEMA flood map service failed: {exc}") from exc
    site.flood_zone, site.flood_zone_subtype = result.zone, result.subtype
    site.flood_sfha, site.flood_geojson = result.sfha, result.geojson
    site.flood_checked_at = utcnow()
    db.commit()
    return {"zone": result.zone, "subtype": result.subtype, "sfha": result.sfha, "polygons": result.geojson}


@sites.get("/{site_id}/forecast")
def site_forecast(site_id: int, days: int = DaysParam, db: Session = Depends(get_db), nws: NWSClient = Depends(get_nws)):
    """Day-by-day forecast and rule hits for one site."""
    site = _get_site(db, site_id)
    report = build_risk_report(db, nws, days, sites=[site])
    return report["sites"][0]


@sites.get("/{site_id}/work-windows")
def work_windows(
    site_id: int,
    hours: int = Query(6, ge=1, le=16, description="Consecutive hours the job needs"),
    start_hour: int = Query(7, ge=0, le=23, description="Working day starts (local hour)"),
    end_hour: int = Query(18, ge=1, le=24, description="Working day ends (local hour)"),
    max_rain_chance_pct: float = Query(30, ge=0, le=100),
    max_gust_mph: float | None = Query(25, ge=0, description="Omit the limit with a high value, e.g. 200"),
    max_wind_mph: float | None = Query(None, ge=0),
    min_temp_f: float | None = Query(None, description="e.g. 40 for a concrete pour"),
    max_temp_f: float | None = Query(None, description="e.g. 90 for crew heat limits"),
    days: int = DaysParam,
    db: Session = Depends(get_db),
    nws: NWSClient = Depends(get_nws),
):
    """Find dry, workable stretches of hours: "Is there a dry 6-hour window on Thursday for the pour?"

    Each day lists every window at least `hours` long inside the working day, longest first,
    or what blocked it (rain, rain chance, gusts, temperature).
    """
    if end_hour - start_hour < hours:
        raise HTTPException(422, f"A {hours}-hour window doesn't fit between {start_hour}:00 and {end_hour}:00")
    site = _get_site(db, site_id)
    forecast = site_forecasts(db, nws, [site]).get(site.id)
    if not isinstance(forecast, SiteForecast):
        raise HTTPException(503, f"No forecast available for this site ({forecast or 'outside NWS coverage'})")
    criteria = WindowCriteria(
        hours=hours, start_hour=start_hour, end_hour=end_hour, max_rain_chance_pct=max_rain_chance_pct,
        max_gust_mph=max_gust_mph, max_wind_mph=max_wind_mph, min_temp_f=min_temp_f, max_temp_f=max_temp_f,
    )
    return {
        "site_id": site.id,
        "name": site.name,
        "time_zone": forecast.time_zone,
        "forecast_source": forecast.source,
        "criteria": criteria.to_dict(),
        "days": find_windows(forecast.layers, forecast.time_zone, criteria, days),
    }


# -- Rules ----------------------------------------------------------------------

rules = APIRouter(prefix="/api/rules", tags=["rules"])


@rules.get("")
def list_rules(db: Session = Depends(get_db)):
    return [rule_to_dict(r) for r in db.scalars(select(RiskRule).order_by(RiskRule.id))]


@rules.post("", status_code=201)
def create_rule(body: RuleCreate, db: Session = Depends(get_db)):
    rule = RiskRule(**body.model_dump())
    db.add(rule)
    db.commit()
    return rule_to_dict(rule)


@rules.patch("/{rule_id}")
def update_rule(rule_id: int, body: RuleUpdate, db: Session = Depends(get_db)):
    rule = _get_rule(db, rule_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        if key == "tags":
            rule.tags = value or []  # null or [] -> every site
        elif value is not None or key == "description":
            setattr(rule, key, value)
    db.commit()
    return rule_to_dict(rule)


@rules.delete("/{rule_id}", status_code=204)
def delete_rule(rule_id: int, db: Session = Depends(get_db)):
    db.delete(_get_rule(db, rule_id))
    db.commit()
    return Response(status_code=204)


# -- Risk report, digest, misc -------------------------------------------------

api = APIRouter(prefix="/api")


@api.get("/risks", tags=["risks"])
def risks(days: int = DaysParam, db: Session = Depends(get_db), nws: NWSClient = Depends(get_nws)):
    """Every active site's risk level, day by day, plus a `by_day` list of at-risk sites."""
    return build_risk_report(db, nws, days)


@api.get("/metrics", tags=["rules"])
def metrics():
    """Weather values a rule can check."""
    return [{"metric": k, "label": label, "unit": unit} for k, (label, unit, _) in METRICS.items()]


@api.post("/geocode", response_model=GeocodeOut, tags=["sites"])
def geocode(body: GeocodeRequest, http: httpx.Client = Depends(get_http)):
    """Look up an address without saving it (U.S. Census geocoder)."""
    return GeocodeOut(**_geocode(body.address, http).__dict__)


@api.get("/digest", response_model=DigestOut, tags=["digest"])
def preview_digest(
    days: int = DaysParam,
    db: Session = Depends(get_db),
    nws: NWSClient = Depends(get_nws),
    settings: Settings = Depends(get_app_settings),
):
    digest = build_digest(build_risk_report(db, nws, days), settings.company_name, f"{settings.public_base_url}/")
    return DigestOut(**digest.__dict__)


@api.post("/digest/send", response_model=DigestOut, tags=["digest"])
def send_digest_now(request: Request, days: int = DaysParam, settings: Settings = Depends(get_app_settings)):
    if not (settings.slack_webhook_url or (settings.smtp_host and settings.digest_to)):
        raise HTTPException(400, "No delivery channel set. Configure SLACK_WEBHOOK_URL or SMTP_HOST + DIGEST_TO.")
    try:
        digest = run_digest(request.app.state.session_factory, request.app.state.http, settings, True, days)
    except Exception as exc:
        log.exception("Digest delivery failed")
        raise HTTPException(502, f"Delivery failed: {exc}") from exc
    return DigestOut(**digest.__dict__)


# -- GIS: alerts, overlays, exports, refresh ---------------------------------------

gis = APIRouter(prefix="/api", tags=["gis"])


def _need_gdal() -> None:
    if not HAS_GDAL:
        raise HTTPException(503, "This feature needs GDAL. Run the app with Docker (see README).")


@gis.get("/alerts")
def active_alerts(
    db: Session = Depends(get_db), nws: NWSClient = Depends(get_nws), settings: Settings = Depends(get_app_settings)
):
    """GeoJSON of active NWS alerts affecting your sites (zone-based alerts drawn from zone outlines)."""
    from app.gis.alerts import alerts_for_sites, alerts_geojson, refresh_alerts

    site_list = list(db.scalars(select(Site).where(Site.active)))
    if not settings.alerts_enabled or not site_list:
        return {"type": "FeatureCollection", "features": []}
    try:
        refresh_alerts(db, nws.http, settings)
    except Exception as exc:
        log.warning("Could not refresh NWS alerts: %s", exc)
        db.rollback()
    matched = alerts_for_sites(db, site_list, nws.resolve_points(site_list))
    return alerts_geojson(db, nws.http, settings, matched, {s.id: s.name for s in site_list})


@gis.get("/flood-zones")
def flood_zones(db: Session = Depends(get_db)):
    """GeoJSON of FEMA flood zone polygons around each active site (from the last flood check)."""
    features = []
    for site in db.scalars(select(Site).where(Site.active, Site.flood_geojson.is_not(None))):
        for feature in (site.flood_geojson or {}).get("features", []):
            features.append({**feature, "properties": {**feature["properties"], "site_id": site.id, "site": site.name}})
    return {"type": "FeatureCollection", "features": features}


@gis.get("/overlays")
def overlays(settings: Settings = Depends(get_app_settings)):
    """Weather raster overlays available as map tiles (built by the GIS refresh)."""
    return list_overlays(settings)


@gis.get("/overlays/{name}.tif")
def overlay_geotiff(name: str, settings: Settings = Depends(get_app_settings)):
    """The overlay's data as a Cloud-Optimized GeoTIFF (real values: inches or mph)."""
    path = overlay_dir(settings) / f"{name}.tif"
    if name not in OVERLAYS or not path.exists():
        raise HTTPException(404, "Overlay not built yet. Run the GIS refresh.")
    return FileResponse(path, media_type="image/tiff; application=geotiff; profile=cloud-optimized", filename=f"{name}.tif")


@gis.get("/export/sites.{fmt}")
def export_sites(fmt: str, days: int = DaysParam, db: Session = Depends(get_db), nws: NWSClient = Depends(get_nws)):
    """This week's risk report as GIS data: geojson, gpkg (GeoPackage), kml, or shp (zipped Shapefile)."""
    from app.gis.export import FORMATS, export_report

    if fmt not in FORMATS:
        raise HTTPException(404, f"Unknown format. Use one of: {', '.join(FORMATS)}")
    _need_gdal()
    content, media_type, filename = export_report(build_risk_report(db, nws, days), fmt)
    return Response(content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@gis.get("/gis/status")
def gis_status(db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)):
    meta = db.get(AppMeta, "gis_status")
    return {
        "gdal_version": GDAL_VERSION,
        "postgis": has_postgis(db),
        "forecast_source": settings.forecast_source,
        "refresh_every_minutes": settings.gis_refresh_minutes or None,
        "overlays": [o["name"] for o in list_overlays(settings)],
        **(meta.value if meta else {}),
    }


@gis.post("/gis/refresh", status_code=202)
def gis_refresh(request: Request, steps: str = Query(",".join(STEPS), description=f"Comma-separated: {', '.join(STEPS)}")):
    """Start a GIS refresh in the background (NDFD + MRMS take a minute or two). Check /api/gis/status."""
    chosen = tuple(s.strip() for s in steps.split(",") if s.strip())
    unknown = set(chosen) - set(STEPS)
    if unknown:
        raise HTTPException(422, f"Unknown steps: {', '.join(sorted(unknown))}")
    state = request.app.state
    threading.Thread(
        target=run_refresh, args=(state.session_factory, state.http, state.settings, chosen), daemon=True
    ).start()
    return {"started": chosen, "status": "/api/gis/status"}


READ_METHODS = {"GET", "HEAD", "OPTIONS"}
# POSTs that only look things up; everything else that writes is refused in read-only mode.
READ_ONLY_ALLOWED = {"/api/geocode"}


# -- App factory -------------------------------------------------------------------

def create_app(settings: Settings | None = None, http: httpx.Client | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine, session_factory = make_engine(settings.database_url)
        init_db(engine)
        with session_factory() as session:
            seed_default_rules(session)
        client = http or httpx.Client()
        app.state.settings = settings
        app.state.session_factory = session_factory
        app.state.http = client
        configure_gdal(settings)
        schedulers = []
        if settings.digest_send_time:
            schedulers.append(DigestScheduler(session_factory, client, settings))
        if settings.gis_refresh_minutes > 0:
            schedulers.append(GisScheduler(session_factory, client, settings))
        for scheduler in schedulers:
            scheduler.start()
        yield
        for scheduler in schedulers:
            scheduler.stop()
        if http is None:
            client.close()
        engine.dispose()

    app = FastAPI(
        title="Weather Risk Alerts for Job Sites",
        version=__version__,
        description="Flags job sites facing rain, wind, heat, or freeze problems in the coming week, "
        "using National Weather Service forecasts.",
        lifespan=lifespan,
    )
    @app.middleware("http")
    async def read_only_guard(request: Request, call_next):
        # Settings are read per request so tests (and the lifespan) can swap them.
        current = getattr(request.app.state, "settings", settings)
        if (
            current.read_only
            and request.method not in READ_METHODS
            and request.url.path.startswith("/api/")
            and request.url.path not in READ_ONLY_ALLOWED
        ):
            return JSONResponse(
                {"detail": "This is a read-only demo: sites, rules, and digests can't be changed here."},
                status_code=403,
            )
        return await call_next(request)

    app.include_router(sites)
    app.include_router(rules)
    app.include_router(api)
    app.include_router(gis)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    tiles = tiles_dir(settings)
    tiles.mkdir(parents=True, exist_ok=True)
    app.mount("/tiles", StaticFiles(directory=tiles), name="tiles")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health", tags=["meta"])
    def health():
        current = getattr(app.state, "settings", settings)
        return {"status": "ok", "version": __version__, "read_only": current.read_only}

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
