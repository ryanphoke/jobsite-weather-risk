"""FastAPI application: job sites, risk rules, risk report, digest, and the map."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Iterator

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import __version__
from app.config import Settings, get_settings
from app.db import init_db, make_engine
from app.digest import DigestScheduler, build_digest, run_digest
from app.geocode import AddressNotFound, GeocodeError, geocode_address
from app.models import RiskRule, Site
from app.nws import NWSClient
from app.risk import METRICS, build_risk_report, rule_to_dict, seed_default_rules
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
    if lat is None:
        match = _geocode(address, http)
        address, lat, lon = match.matched_address, match.latitude, match.longitude
    site = Site(name=body.name, address=address, latitude=lat, longitude=lon, notes=body.notes)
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
    for key, value in changes.items():
        if value is not None or key in {"notes", "address"}:
            setattr(site, key, value)
    db.commit()
    return site


@sites.delete("/{site_id}", status_code=204)
def delete_site(site_id: int, db: Session = Depends(get_db)):
    db.delete(_get_site(db, site_id))
    db.commit()
    return Response(status_code=204)


@sites.get("/{site_id}/forecast")
def site_forecast(site_id: int, days: int = DaysParam, db: Session = Depends(get_db), nws: NWSClient = Depends(get_nws)):
    """Day-by-day forecast and rule hits for one site."""
    site = _get_site(db, site_id)
    report = build_risk_report(db, nws, days, sites=[site])
    return report["sites"][0]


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
        if value is not None or key == "description":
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
        scheduler = None
        if settings.digest_send_time:
            scheduler = DigestScheduler(session_factory, client, settings)
            scheduler.start()
        yield
        if scheduler:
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
    app.include_router(sites)
    app.include_router(rules)
    app.include_router(api)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health", tags=["meta"])
    def health():
        return {"status": "ok", "version": __version__}

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
