"""Active NWS watches, warnings, and advisories, matched to job sites.

Most NWS alerts (about 97% when this was written) have no polygon; they name the
forecast zones and counties they cover (UGC codes like ILZ104 or ILC031). So a
site matches an alert in either of two ways:

1. **Polygon match**: the alert's polygon intersects the site. On PostGIS this
   is a spatial SQL join (``ST_Intersects`` on a GiST-indexed column); otherwise
   OGR, or a plain-Python point-in-polygon test.
2. **Zone match**, only for alerts *without* a polygon: the alert's UGC list
   includes the site's forecast zone or county (from the cached ``/points``
   lookup).

When an alert has a polygon, the polygon is the warned area (NWS "storm-based"
warnings). Its UGC list only names the counties the polygon touches. A
river-reach Flood Warning lists the whole county, but only the river corridor
is actually warned, so a polygon alert is never matched by zone code.

To draw zone-based alerts on the map, zone outlines are fetched once, simplified
with OGR, cached, and merged per alert.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import has_postgis, utcnow
from app.gis import geo
from app.models import AppMeta, GridPoint, NwsAlert, NwsZone, Site

log = logging.getLogger(__name__)

ALERTS_URL = "https://api.weather.gov/alerts/active"
ZONE_URL = "https://api.weather.gov/zones/{kind}/{code}"
LEVEL_FOR_SEVERITY = {"Extreme": "warning", "Severe": "warning", "Moderate": "watch", "Minor": "watch"}
MAX_ZONES_PER_ALERT = 60


def _utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc).replace(tzinfo=None)
    except ValueError:
        return None


def _headers(settings: Settings) -> dict:
    return {"User-Agent": settings.nws_user_agent, "Accept": "application/geo+json"}


def refresh_alerts(session: Session, http: httpx.Client, settings: Settings, force: bool = False) -> int | None:
    """Replace the stored alerts with the current national feed. Returns the count, or None if still fresh."""
    meta = session.get(AppMeta, "alerts")
    if not force and meta and meta.value.get("fetched_at"):
        age = utcnow() - datetime.fromisoformat(meta.value["fetched_at"])
        if age < timedelta(minutes=settings.alerts_ttl_minutes):
            return None

    response = http.get(
        ALERTS_URL,
        params={"status": "actual", "message_type": "alert,update"},
        headers=_headers(settings),
        timeout=60,
    )
    response.raise_for_status()
    features = response.json().get("features") or []

    ignored = {e.lower() for e in settings.alert_events_ignored}
    now = utcnow()
    rows: dict[str, NwsAlert] = {}
    for feature in features:
        p = feature.get("properties") or {}
        event = p.get("event") or "Alert"
        ends = _utc(p.get("ends")) or _utc(p.get("expires"))
        if event.lower() in ignored or (ends and ends < now) or not p.get("id"):
            continue
        rows[p["id"]] = NwsAlert(
            id=p["id"],
            event=event,
            severity=p.get("severity") or "Unknown",
            headline=p.get("headline"),
            onset=_utc(p.get("onset")) or _utc(p.get("effective")),
            ends=ends,
            ugc=list((p.get("geocode") or {}).get("UGC") or []),
            geometry=feature.get("geometry"),
            fetched_at=now,
        )

    session.execute(delete(NwsAlert))
    session.add_all(rows.values())
    session.flush()
    if has_postgis(session):
        # Mirror GeoJSON into the indexed PostGIS column. NWS polygons are
        # occasionally self-intersecting, so make them valid on the way in.
        session.execute(text(
            "UPDATE nws_alerts SET geom = ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(geometry::text), 4326)) "
            "WHERE geometry IS NOT NULL"
        ))
    session.merge(AppMeta(key="alerts", value={"fetched_at": now.isoformat(), "count": len(rows)}))
    session.commit()
    return len(rows)


def _spatial_matches(session: Session, sites: list[Site], alerts: list[NwsAlert]) -> set[tuple[str, int]]:
    with_geometry = [a for a in alerts if a.geometry]
    if not with_geometry or not sites:
        return set()
    if has_postgis(session):
        rows = session.execute(
            text(
                """
                SELECT a.id, s.id
                FROM nws_alerts a
                JOIN sites s ON ST_Intersects(
                    a.geom,
                    COALESCE(
                        ST_SetSRID(ST_GeomFromGeoJSON(s.footprint::text), 4326),
                        ST_SetSRID(ST_MakePoint(s.longitude, s.latitude), 4326)
                    )
                )
                WHERE a.geom IS NOT NULL AND s.id = ANY(:site_ids)
                """
            ),
            {"site_ids": [s.id for s in sites]},
        )
        return {(alert_id, site_id) for alert_id, site_id in rows}
    return {(a.id, s.id) for a in with_geometry for s in sites if geo.intersects(a.geometry, s)}


def alerts_for_sites(
    session: Session, sites: list[Site], points: dict[int, GridPoint | Exception]
) -> dict[int, list[NwsAlert]]:
    alerts = list(session.scalars(select(NwsAlert)))
    by_ugc: dict[str, list[NwsAlert]] = defaultdict(list)
    for alert in alerts:
        if alert.geometry:
            continue  # polygon alerts are matched spatially only (see module docstring)
        for code in alert.ugc or []:
            by_ugc[code].append(alert)

    matched: dict[int, dict[str, NwsAlert]] = {site.id: {} for site in sites}
    for site in sites:
        point = points.get(site.id)
        if isinstance(point, GridPoint):
            for code in point.zone_codes:
                for alert in by_ugc.get(code, []):
                    matched[site.id][alert.id] = alert
    by_id = {a.id: a for a in alerts}
    for alert_id, site_id in _spatial_matches(session, sites, alerts):
        matched[site_id][alert_id] = by_id[alert_id]

    return {
        site_id: sorted(found.values(), key=lambda a: (a.onset or datetime.min, a.event))
        for site_id, found in matched.items()
    }


def _local_label(moment: datetime, tz: ZoneInfo) -> str:
    local = moment.replace(tzinfo=timezone.utc).astimezone(tz)
    hour = local.strftime("%I").lstrip("0") or "12"
    return f"{local:%a} {hour} {local:%p}"


def alert_hits_for_day(alerts: list[NwsAlert], day: date, tz_name: str) -> list[dict]:
    """Alerts in effect at any point during the site's local calendar day, as rule-hit dicts."""
    tz = ZoneInfo(tz_name)
    start = datetime.combine(day, time.min, tz).astimezone(timezone.utc).replace(tzinfo=None)
    end = start + timedelta(days=1)
    hits = []
    for alert in alerts:
        if (alert.onset and alert.onset >= end) or (alert.ends and alert.ends <= start):
            continue
        until = f" until {_local_label(alert.ends, tz)}" if alert.ends else ""
        hits.append(
            {
                "rule_id": None,
                "rule": f"NWS {alert.event}",
                "metric": "nws_alert",
                "value": None,
                "operator": None,
                "threshold": None,
                "severity": LEVEL_FOR_SEVERITY.get(alert.severity, "watch"),
                "message": f"NWS {alert.event}{until}",
                "alert_id": alert.id,
            }
        )
    return hits


# -- Drawing alerts on the map ----------------------------------------------------------

def _zone_kind(code: str) -> str:
    return "county" if len(code) == 6 and code[2] == "C" else "forecast"


def ensure_zone_geometries(session: Session, http: httpx.Client, settings: Settings, codes: set[str]) -> None:
    """Fetch and cache simplified outlines for any zones we haven't seen yet."""
    known = set(session.scalars(select(NwsZone.code).where(NwsZone.code.in_(codes)))) if codes else set()
    missing = sorted(codes - known)
    if not missing:
        return

    def fetch(code: str) -> tuple[str, dict | None]:
        try:
            r = http.get(ZONE_URL.format(kind=_zone_kind(code), code=code), headers=_headers(settings), timeout=60)
            r.raise_for_status()
            geometry = r.json().get("geometry")
            return code, geo.simplify(geometry, 0.005) if geometry else None
        except Exception as exc:  # one bad zone shouldn't block the rest
            log.warning("Zone %s: %s", code, exc)
            return code, None

    with ThreadPoolExecutor(max_workers=settings.nws_max_workers) as pool:
        results = list(pool.map(fetch, missing))
    for code, geometry in results:
        session.merge(NwsZone(code=code, geometry=geometry, fetched_at=utcnow()))
    session.commit()


def alerts_geojson(
    session: Session,
    http: httpx.Client,
    settings: Settings,
    site_alerts: dict[int, list[NwsAlert]],
    site_names: dict[int, str],
) -> dict:
    """FeatureCollection of alerts affecting the given sites, with drawable outlines."""
    alerts: dict[str, NwsAlert] = {}
    sites_for: dict[str, list[str]] = defaultdict(list)
    for site_id, found in site_alerts.items():
        for alert in found:
            alerts[alert.id] = alert
            sites_for[alert.id].append(site_names[site_id])

    needed = set()
    for alert in alerts.values():
        if not alert.geometry:
            needed.update((alert.ugc or [])[:MAX_ZONES_PER_ALERT])
    ensure_zone_geometries(session, http, settings, needed)
    zones = {z.code: z.geometry for z in session.scalars(select(NwsZone).where(NwsZone.code.in_(needed)))} if needed else {}

    features = []
    for alert in alerts.values():
        geometry = alert.geometry or geo.union(zones.get(c) for c in (alert.ugc or [])[:MAX_ZONES_PER_ALERT])
        features.append(
            {
                "type": "Feature",
                "geometry": geometry,
                "properties": {
                    "id": alert.id,
                    "event": alert.event,
                    "severity": alert.severity,
                    "level": LEVEL_FOR_SEVERITY.get(alert.severity, "watch"),
                    "headline": alert.headline,
                    "onset": alert.onset.isoformat() + "Z" if alert.onset else None,
                    "ends": alert.ends.isoformat() + "Z" if alert.ends else None,
                    "sites": sorted(sites_for[alert.id]),
                    "geometry_source": "polygon" if alert.geometry else "zones",
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}
