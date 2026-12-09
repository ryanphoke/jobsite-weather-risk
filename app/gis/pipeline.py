"""The GIS refresh: alerts, flood zones, NDFD forecast rasters, MRMS observed rain, overlays.

    python -m app.gis.pipeline                     # everything
    python -m app.gis.pipeline --steps mrms,ndfd   # just some steps

With GIS_REFRESH_MINUTES set, the API server runs this in the background.
"""

from __future__ import annotations

import argparse
import json
import logging
import threading
import time
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db import utcnow
from app.gis import HAS_GDAL, configure_gdal, require_gdal
from app.models import AppMeta, ForecastCache, Site, SiteRainfall

log = logging.getLogger(__name__)

STEPS = ("alerts", "flood", "ndfd", "mrms")
RAIN_WINDOWS = (24, 72)
FLOOD_RECHECK = timedelta(days=30)
FEMA_PAUSE_SECONDS = 1.0
_run_lock = threading.Lock()


def _active_sites(session: Session) -> list[Site]:
    return list(session.scalars(select(Site).where(Site.active).order_by(Site.id)))


def step_alerts(session: Session, http: httpx.Client, settings: Settings) -> dict:
    from app.gis.alerts import alerts_for_sites, ensure_zone_geometries, refresh_alerts
    from app.nws import NWSClient

    count = refresh_alerts(session, http, settings, force=True)
    sites = _active_sites(session)
    points = NWSClient(session, http, settings).resolve_points(sites)
    matched = alerts_for_sites(session, sites, points)
    # Pre-fetch zone outlines so the map draws zone-based alerts without waiting.
    codes = {c for found in matched.values() for a in found if not a.geometry for c in (a.ugc or [])[:60]}
    ensure_zone_geometries(session, http, settings, codes)
    return {"alerts": count, "sites_with_alerts": sum(1 for v in matched.values() if v)}


def step_flood(session: Session, http: httpx.Client, settings: Settings, force: bool = False) -> dict:
    require_gdal()
    from app.gis.flood import lookup_flood_zone

    checked, failed = 0, 0
    for site in _active_sites(session):
        if not force and site.flood_checked_at and utcnow() - site.flood_checked_at < FLOOD_RECHECK:
            continue
        try:
            result = lookup_flood_zone(site, settings)
        except Exception as exc:
            failed += 1
            log.warning("Flood lookup failed for site %s: %s", site.id, exc)
            continue
        site.flood_zone, site.flood_zone_subtype = result.zone, result.subtype
        site.flood_sfha, site.flood_geojson = result.sfha, result.geojson
        site.flood_checked_at = utcnow()
        session.commit()
        checked += 1
        time.sleep(FEMA_PAUSE_SECONDS)  # FEMA resets connections when hit back-to-back
    return {"checked": checked, "failed": failed}


def step_ndfd(session: Session, http: httpx.Client, settings: Settings) -> dict:
    require_gdal()
    from app.gis.ndfd import NDFDArchive
    from app.gis.overlays import publish_overlay

    archive = NDFDArchive(settings)
    synced = archive.sync()
    sites = _active_sites(session)
    sample = archive.sample(sites)

    issued = sample.issued.isoformat() + "Z" if sample.issued else None
    for site_id, layers in sample.site_layers.items():
        session.merge(ForecastCache(grid_key=f"ndfd/site/{site_id}", layers=layers, update_time=issued, fetched_at=utcnow()))
    session.commit()

    overlays = []
    if sample.gust_max_ms is not None:
        publish_overlay("peak-gust-7day", sample.gust_max_ms * 2.236936, sample.grid, *sample.gust_window, settings)
        overlays.append("peak-gust-7day")
    if sample.qpf_total_mm is not None:
        publish_overlay("forecast-rain-3day", sample.qpf_total_mm / 25.4, sample.grid, *sample.qpf_window, settings)
        overlays.append("forecast-rain-3day")
    return {
        **synced,
        "issued": issued,
        "sites_sampled": len(sample.site_layers),
        "sites_outside_grid": sample.outside,
        "multi_cell_sites": {k: v for k, v in sample.site_cells.items() if v > 1},
        "overlays": overlays,
    }


def step_mrms(session: Session, http: httpx.Client, settings: Settings, now=None) -> dict:
    require_gdal()
    import numpy as np

    from app.gis import geo
    from app.gis.mrms import MRMSArchive
    from app.gis.overlays import publish_overlay
    from app.gis.raster import NODATA, zonal_stats, zone_pixels

    archive = MRMSArchive(settings)
    ingest = archive.ingest(max(RAIN_WINDOWS), now=now)
    sites = _active_sites(session)
    windows = {}
    for hours in RAIN_WINDOWS:
        acc = archive.accumulate(hours)
        if acc is None:
            continue
        windows[f"{hours}h"] = {"hours_used": acc.hours_used, "end": acc.end.isoformat() + "Z"}
        for site in sites:
            pixels = zone_pixels(acc.grid, geo.site_zone(site, settings.site_buffer_m))
            stats = zonal_stats(acc.array, pixels, NODATA) if pixels is not None else None
            session.merge(
                SiteRainfall(
                    site_id=site.id,
                    window_hours=hours,
                    max_mm=stats["max"] if stats else None,
                    mean_mm=stats["mean"] if stats else None,
                    pixels=stats["count"] if stats else 0,
                    hours_used=acc.hours_used,
                    period_start=acc.start,
                    period_end=acc.end,
                    computed_at=utcnow(),
                )
            )
        session.commit()
        if hours == 72:
            # Convert in place: a CONUS grid is 98 MB, and a server may only have 1-2 GB.
            inches = acc.array
            inches[inches == NODATA] = np.nan
            inches /= np.float32(25.4)
            publish_overlay("observed-rain-72h", inches, acc.grid, acc.start, acc.end, settings)
        acc = None  # free this window's grid before summing the next one
    return {**ingest, "windows": windows}


STEP_FUNCS = {"alerts": step_alerts, "flood": step_flood, "ndfd": step_ndfd, "mrms": step_mrms}


def run_refresh(
    session_factory: sessionmaker, http: httpx.Client, settings: Settings, steps: tuple[str, ...] = STEPS
) -> dict:
    """Run the requested steps; one failing step doesn't stop the others. Status is saved for /api/gis/status."""
    if not _run_lock.acquire(blocking=False):
        return {"skipped": "A refresh is already running"}
    try:
        configure_gdal(settings)
        status = {"started_at": utcnow().isoformat() + "Z", "steps": {}}
        for step in steps:
            if step not in STEP_FUNCS:
                status["steps"][step] = {"ok": False, "error": "unknown step"}
                continue
            if step != "alerts" and not HAS_GDAL:
                status["steps"][step] = {"ok": False, "error": "GDAL not installed"}
                continue
            if step == "alerts" and not settings.alerts_enabled or step == "flood" and not settings.flood_lookup:
                status["steps"][step] = {"ok": True, "skipped": "disabled"}
                continue
            started = time.monotonic()
            with session_factory() as session:
                try:
                    result = STEP_FUNCS[step](session, http, settings)
                    status["steps"][step] = {"ok": True, **result}
                except Exception as exc:
                    session.rollback()
                    log.exception("GIS step %s failed", step)
                    status["steps"][step] = {"ok": False, "error": f"{exc.__class__.__name__}: {exc}"}
            status["steps"][step]["seconds"] = round(time.monotonic() - started, 1)
            log.info("GIS step %s: %s", step, status["steps"][step])
        status["finished_at"] = utcnow().isoformat() + "Z"
        with session_factory() as session:
            previous = session.get(AppMeta, "gis_status")
            merged = dict(previous.value) if previous else {}
            merged.update({"last_run": status, **{f"last_{k}": v | {"at": status["finished_at"]} for k, v in status["steps"].items()}})
            session.merge(AppMeta(key="gis_status", value=json.loads(json.dumps(merged, default=str))))
            session.commit()
        return status
    finally:
        _run_lock.release()


class GisScheduler(threading.Thread):
    def __init__(self, session_factory: sessionmaker, http: httpx.Client, settings: Settings):
        super().__init__(name="gis-refresh", daemon=True)
        self.session_factory, self.http, self.settings = session_factory, http, settings
        self._stop_event = threading.Event()

    def run(self) -> None:
        if self._stop_event.wait(10):  # let the server finish starting
            return
        while True:
            try:
                run_refresh(self.session_factory, self.http, self.settings)
            except Exception:
                log.exception("GIS refresh failed")
            if self._stop_event.wait(self.settings.gis_refresh_minutes * 60):
                return

    def stop(self) -> None:
        self._stop_event.set()


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh alerts, flood zones, NDFD, and MRMS data.")
    parser.add_argument("--steps", default=",".join(STEPS), help=f"comma-separated subset of {','.join(STEPS)}")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from app.db import init_db, make_engine

    settings = get_settings()
    engine, session_factory = make_engine(settings.database_url)
    init_db(engine)
    with httpx.Client() as http:
        status = run_refresh(session_factory, http, settings, tuple(s.strip() for s in args.steps.split(",") if s.strip()))
    print(json.dumps(status, indent=2, default=str))


if __name__ == "__main__":
    main()
