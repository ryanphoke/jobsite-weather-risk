"""Risk rules: compare each site's daily forecast against configurable thresholds."""

from __future__ import annotations

import logging
import operator as op
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.forecast import DaySummary, summarize
from app.models import ForecastCache, GridPoint, RiskRule, Site, SiteRainfall
from app.nws import NWSClient, SiteForecast

log = logging.getLogger(__name__)

# metric key -> (plain-English label, unit, decimals when displayed)
METRICS: dict[str, tuple[str, str, int]] = {
    "precip_in": ("Rainfall", "in", 2),
    "precip_chance_pct": ("Chance of rain", "%", 0),
    "wind_mph": ("Sustained wind", "mph", 0),
    "gust_mph": ("Wind gusts", "mph", 0),
    "heat_index_f": ("Heat index", "°F", 0),
    "temp_max_f": ("High temperature", "°F", 0),
    "temp_min_f": ("Low temperature", "°F", 0),
    # Radar-observed rain over the site (MRMS); checked on the current day only.
    "observed_rain_24h_in": ("Rain in past 24 h", "in", 2),
    "observed_rain_72h_in": ("Rain in past 72 h", "in", 2),
}
PRECIP_METRICS = {"precip_in", "observed_rain_24h_in", "observed_rain_72h_in"}

OPERATORS = {">": op.gt, ">=": op.ge, "<": op.lt, "<=": op.le}

LEVELS = ("none", "watch", "warning")
LEVEL_RANK = {level: rank for rank, level in enumerate(LEVELS)}

DEFAULT_RULES = [
    {
        "name": "Heavy rain",
        "metric": "precip_in",
        "operator": ">",
        "threshold": 1.0,
        "severity": "warning",
        "description": "More than 1 inch of rain in a day: mud, washouts, pour and paving delays.",
    },
    {
        "name": "Wet day",
        "metric": "precip_in",
        "operator": ">",
        "threshold": 0.25,
        "severity": "watch",
        "description": "A quarter inch or more: plan covered work and protect open materials.",
    },
    {
        "name": "High winds",
        "metric": "wind_mph",
        "operator": ">",
        "threshold": 30,
        "severity": "warning",
        "description": "Sustained winds over 30 mph: crane, lift, and roofing limits.",
    },
    {
        "name": "Strong gusts",
        "metric": "gust_mph",
        "operator": ">",
        "threshold": 40,
        "severity": "watch",
        "description": "Gusts over 40 mph: secure loose materials, tents, and signage.",
    },
    {
        "name": "Dangerous heat",
        "metric": "heat_index_f",
        "operator": ">",
        "threshold": 100,
        "severity": "warning",
        "description": "Heat index over 100°F: mandatory rest, water, and shade breaks for crews.",
    },
    {
        "name": "Hard freeze",
        "metric": "temp_min_f",
        "operator": "<",
        "threshold": 25,
        "severity": "watch",
        "description": "Lows under 25°F: protect fresh concrete and irrigation, watch for ice.",
    },
]

# Rules added in later versions. Existing installs get them once (tracked in
# app_meta), so a rule the user deleted doesn't come back on restart.
RULES_BY_VERSION = {
    2: [
        {
            "name": "Saturated ground",
            "metric": "observed_rain_72h_in",
            "operator": ">",
            "threshold": 1.5,
            "severity": "watch",
            "description": "Over 1.5 inches fell in the past 3 days (radar): earthwork and heavy equipment "
            "may bog down even if today is dry.",
        }
    ]
}
RULES_VERSION = max(RULES_BY_VERSION)


def seed_default_rules(session: Session) -> int:
    from app.models import AppMeta

    meta = session.get(AppMeta, "rules_version")
    has_rules = session.scalar(select(RiskRule.id).limit(1)) is not None
    to_add: list[dict] = []
    if not has_rules and meta is None:
        to_add = DEFAULT_RULES + [r for v in sorted(RULES_BY_VERSION) for r in RULES_BY_VERSION[v]]
    else:
        current = meta.value.get("version", 1) if meta else 1
        to_add = [r for v in sorted(RULES_BY_VERSION) if v > current for r in RULES_BY_VERSION[v]]
    session.add_all(RiskRule(**rule) for rule in to_add)
    session.merge(AppMeta(key="rules_version", value={"version": RULES_VERSION}))
    session.commit()
    return len(to_add)


def format_value(metric: str, value: float) -> str:
    _, unit, decimals = METRICS[metric]
    text = f"{value:.{decimals}f}"
    return f"{text}{unit}" if unit in {"%", "°F"} else f"{text} {unit}"


@dataclass
class RuleHit:
    rule_id: int
    rule_name: str
    metric: str
    value: float
    operator: str
    threshold: float
    severity: str
    note: str | None = None
    # Other rules on the same value and direction that this hit made redundant
    # ("Wet day" under "Heavy rain", "Too cold to pour" under "Hard freeze").
    also: list[str] = field(default_factory=list)

    @property
    def message(self) -> str:
        label = METRICS[self.metric][0]
        text = (
            f"{label} {format_value(self.metric, self.value)} "
            f"(limit {self.operator} {format_value(self.metric, self.threshold)})"
        )
        return f"{text}, {self.note}" if self.note else text

    def to_dict(self) -> dict:
        _, _, decimals = METRICS[self.metric]
        return {
            "rule_id": self.rule_id,
            "rule": self.rule_name,
            "metric": self.metric,
            "value": round(self.value, decimals),
            "operator": self.operator,
            "threshold": self.threshold,
            "severity": self.severity,
            "also_matched": self.also,
            "message": self.message,
        }


def evaluate_day(day: DaySummary, rules: Iterable[RiskRule]) -> list[RuleHit]:
    hits = []
    for rule in rules:
        if not rule.enabled or rule.metric not in METRICS or rule.operator not in OPERATORS:
            continue
        value = day.metric(rule.metric)
        if value is None:
            continue
        # Compare at display precision so "1.00 in" never trips a "> 1 in" rule.
        shown = round(value, METRICS[rule.metric][2])
        if OPERATORS[rule.operator](shown, rule.threshold):
            hits.append(
                RuleHit(rule.id, rule.name, rule.metric, value, rule.operator, rule.threshold, rule.severity)
            )
    hits.sort(key=lambda h: -LEVEL_RANK.get(h.severity, 0))
    return hits


def collapse_hits(hits: list[RuleHit]) -> list[RuleHit]:
    """One hit per value and direction: the most severe, then the most extreme limit.

    1.5 in of rain trips both "Heavy rain" (> 1 in) and "Wet day" (> 0.25 in); a 19°F low
    trips "Hard freeze" (< 25°F) and "Too cold to pour" (< 40°F). Saying it twice is noise,
    so the stronger hit stays and names the others in `also`.
    """
    def strength(hit: RuleHit) -> tuple:
        extreme = hit.threshold if hit.operator in (">", ">=") else -hit.threshold
        return LEVEL_RANK.get(hit.severity, 0), extreme

    kept: dict[tuple, RuleHit] = {}
    for hit in hits:
        key = (hit.metric, hit.operator in (">", ">="))
        current = kept.get(key)
        if current is None:
            kept[key] = hit
        elif strength(hit) > strength(current):
            hit.also = [current.rule_name, *current.also, *hit.also]
            kept[key] = hit
        else:
            current.also.append(hit.rule_name)
    return sorted(kept.values(), key=lambda h: -LEVEL_RANK.get(h.severity, 0))


def worst_level(levels: Iterable[str]) -> str:
    return max(levels, key=lambda lvl: LEVEL_RANK.get(lvl, 0), default="none")


def rule_to_dict(rule: RiskRule) -> dict:
    return {
        "id": rule.id,
        "name": rule.name,
        "metric": rule.metric,
        "metric_label": METRICS.get(rule.metric, (rule.metric,))[0],
        "operator": rule.operator,
        "threshold": rule.threshold,
        "unit": METRICS.get(rule.metric, ("", ""))[1],
        "severity": rule.severity,
        "description": rule.description,
        "enabled": rule.enabled,
        "tags": rule.tags or [],
    }


def rule_applies(rule: RiskRule, site: Site) -> bool:
    """Untagged rules check every site; tagged rules only sites sharing a tag."""
    return not rule.tags or bool(set(rule.tags) & set(site.tags or []))


def site_to_dict(site: Site) -> dict:
    flood = None
    if site.flood_checked_at:
        flood = {
            "zone": site.flood_zone,
            "subtype": site.flood_zone_subtype,
            "sfha": bool(site.flood_sfha),
            "checked_at": site.flood_checked_at.isoformat() + "Z",
        }
    return {
        "id": site.id,
        "name": site.name,
        "address": site.address,
        "latitude": site.latitude,
        "longitude": site.longitude,
        "notes": site.notes,
        "footprint": site.footprint,
        "tags": site.tags or [],
        "flood": flood,
    }


def _observed_rain(session: Session, site_ids: list[int]) -> dict[int, dict]:
    """Latest MRMS zonal statistics per site, if computed within the last 6 hours."""
    if not site_ids:
        return {}
    fresh_after = utcnow() - timedelta(hours=6)
    rows = session.scalars(
        select(SiteRainfall).where(SiteRainfall.site_id.in_(site_ids), SiteRainfall.computed_at >= fresh_after)
    )
    out: dict[int, dict] = {}
    for row in rows:
        entry = out.setdefault(row.site_id, {"source": "NOAA MRMS multi-sensor QPE", "period_end": row.period_end.isoformat() + "Z"})
        entry[f"{row.window_hours}h"] = {
            "max_in": None if row.max_mm is None else round(row.max_mm / 25.4, 2),
            "mean_in": None if row.mean_mm is None else round(row.mean_mm / 25.4, 2),
            "cells": row.pixels,
            "hours_used": row.hours_used,
        }
    return out


def _ndfd_forecasts(session: Session, nws: NWSClient, sites: list[Site]) -> dict[int, SiteForecast]:
    """Forecasts sampled from NDFD rasters by the GIS pipeline, if fresh enough."""
    max_age = timedelta(hours=nws.settings.ndfd_max_age_hours)
    rows = {}
    for site in sites:
        row = session.get(ForecastCache, f"ndfd/site/{site.id}")
        if row is not None and utcnow() - row.fetched_at < max_age:
            rows[site.id] = row
    if not rows:
        return {}
    points = nws.resolve_points([s for s in sites if s.id in rows])  # time zone (cached)
    out = {}
    for site_id, row in rows.items():
        point = points.get(site_id)
        if isinstance(point, GridPoint):
            out[site_id] = SiteForecast(
                grid_key=row.grid_key, time_zone=point.time_zone, layers=row.layers,
                fetched_at=row.fetched_at, stale=False, source="ndfd",
            )
    return out


RAIN_LAYER = "quantitativePrecipitation"


def extend_rain(ndfd: SiteForecast, api: SiteForecast) -> SiteForecast:
    """NDFD rain totals (QPF) stop after day 3; continue them with the API's rain for days 4-7.

    API intervals that straddle the end of NDFD coverage are trimmed, with the amount
    scaled to the part that remains, so no hour is counted twice.
    """
    from app.forecast import parse_valid_time

    ours = (ndfd.layers.get(RAIN_LAYER) or {}).get("values") or []
    theirs = api.layers.get(RAIN_LAYER) or {}
    if not theirs.get("values"):
        return ndfd
    covered_until = None
    for item in ours:
        start, length = parse_valid_time(item["validTime"])
        covered_until = max(covered_until or start + length, start + length)
    extra = []
    for item in theirs["values"]:
        if item.get("value") is None:
            continue
        start, length = parse_valid_time(item["validTime"])
        end = start + length
        if covered_until is not None and end <= covered_until:
            continue
        if covered_until is not None and start < covered_until:
            kept = end - covered_until
            hours = int(kept.total_seconds() // 3600)
            if hours < 1:
                continue
            value = item["value"] * (kept / length)
            start = covered_until
        else:
            hours = int(length.total_seconds() // 3600)
            value = item["value"]
        extra.append({"validTime": f"{start.isoformat()}/PT{hours}H", "value": value})
    if not extra:
        return ndfd
    layer = {"uom": theirs.get("uom") or (ndfd.layers.get(RAIN_LAYER) or {}).get("uom"),
             "values": list(ours) + extra}
    return replace(ndfd, layers={**ndfd.layers, RAIN_LAYER: layer}, source="ndfd+api")


def site_forecasts(session: Session, nws: NWSClient, sites: list[Site]) -> dict[int, SiteForecast | Exception | None]:
    """Each site's hourly forecast layers: NDFD when configured and fresh, otherwise the API."""
    forecasts: dict[int, SiteForecast | Exception | None] = {}
    if sites and nws.settings.forecast_source == "ndfd":
        forecasts.update(_ndfd_forecasts(session, nws, sites))
    from_ndfd = set(forecasts)
    # Sites without a fresh NDFD sample use the API outright; NDFD sites still need the
    # API's rain for days 4-7 (cached per grid cell, so this is usually free).
    api = nws.forecasts_for_sites(sites) if sites else {}
    for site in sites:
        fc = api.get(site.id)
        if site.id not in from_ndfd:
            forecasts[site.id] = fc
        elif isinstance(fc, SiteForecast):
            forecasts[site.id] = extend_rain(forecasts[site.id], fc)
    return forecasts


def build_risk_report(
    session: Session,
    nws: NWSClient,
    days: int = 7,
    now: datetime | None = None,
    sites: list[Site] | None = None,
) -> dict:
    """Evaluate every active site against every enabled rule and active NWS alert for the coming days."""
    from app.gis.alerts import alert_hits_for_day, alerts_for_sites, refresh_alerts

    settings = nws.settings
    now = now or datetime.now(timezone.utc)
    if sites is None:
        sites = list(session.scalars(select(Site).where(Site.active).order_by(Site.name)))
    rules = list(session.scalars(select(RiskRule).where(RiskRule.enabled).order_by(RiskRule.id)))

    forecasts = site_forecasts(session, nws, sites)

    site_alerts: dict[int, list] = {}
    if sites and settings.alerts_enabled:
        try:
            refresh_alerts(session, nws.http, settings)
        except Exception as exc:  # keep reporting with the alerts we already have
            log.warning("Could not refresh NWS alerts: %s", exc)
            session.rollback()
        site_alerts = alerts_for_sites(session, sites, nws.resolve_points(sites))
    rain = _observed_rain(session, [s.id for s in sites])

    site_reports = []
    for site in sites:
        entry = site_to_dict(site) | {
            "level": "none",
            "error": None,
            "stale": False,
            "forecast_source": None,
            "forecast_fetched_at": None,
            "observed_rain": rain.get(site.id),
            "alerts": [
                {"id": a.id, "event": a.event, "severity": a.severity, "headline": a.headline,
                 "onset": a.onset.isoformat() + "Z" if a.onset else None,
                 "ends": a.ends.isoformat() + "Z" if a.ends else None}
                for a in site_alerts.get(site.id, [])
            ],
            "days": [],
        }
        forecast = forecasts.get(site.id)
        if forecast is None or isinstance(forecast, Exception):
            entry["level"] = "unavailable"
            entry["error"] = str(forecast) if forecast else "No forecast"
            site_reports.append(entry)
            continue

        entry["stale"] = forecast.stale
        entry["forecast_source"] = forecast.source
        entry["forecast_fetched_at"] = forecast.fetched_at.isoformat() + "Z"
        site_rules = [r for r in rules if rule_applies(r, site)]
        flood_note = None
        if site.flood_sfha and site.flood_zone:
            flood_note = f"raised to a warning: flood zone {site.flood_zone}"
        for index, day in enumerate(summarize(forecast.layers, forecast.time_zone, days, now)):
            if index == 0 and entry["observed_rain"]:
                day.observed_rain_24h_in = (entry["observed_rain"].get("24h") or {}).get("max_in")
                day.observed_rain_72h_in = (entry["observed_rain"].get("72h") or {}).get("max_in")
            hits = evaluate_day(day, site_rules)
            if flood_note:
                for hit in hits:
                    if hit.metric in PRECIP_METRICS and hit.severity == "watch":
                        hit.severity, hit.note = "warning", flood_note
            hits = collapse_hits(hits)
            hit_dicts = [h.to_dict() for h in hits] + alert_hits_for_day(
                site_alerts.get(site.id, []), day.date, forecast.time_zone
            )
            hit_dicts.sort(key=lambda h: -LEVEL_RANK.get(h["severity"], 0))
            entry["days"].append(
                {
                    "date": day.date.isoformat(),
                    "level": worst_level(h["severity"] for h in hit_dicts),
                    "hits": hit_dicts,
                    "forecast": day.to_dict(),
                }
            )
        entry["level"] = worst_level(d["level"] for d in entry["days"])
        site_reports.append(entry)

    dates = sorted({d["date"] for s in site_reports for d in s["days"]})
    by_day = []
    for date_str in dates:
        at_risk = []
        for s in site_reports:
            for d in s["days"]:
                if d["date"] == date_str and d["level"] != "none":
                    at_risk.append(
                        {"site_id": s["id"], "name": s["name"], "level": d["level"], "hits": d["hits"]}
                    )
        at_risk.sort(key=lambda x: (-LEVEL_RANK[x["level"]], x["name"]))
        by_day.append({"date": date_str, "sites": at_risk})

    counts = {level: sum(1 for s in site_reports if s["level"] == level) for level in (*LEVELS, "unavailable")}
    return {
        "generated_at": now.isoformat(),
        "days_ahead": days,
        "dates": dates,
        "forecast_source": settings.forecast_source,
        "summary": {
            "sites_total": len(site_reports),
            "sites_at_risk": counts["watch"] + counts["warning"],
            "warning": counts["warning"],
            "watch": counts["watch"],
            "clear": counts["none"],
            "unavailable": counts["unavailable"],
            "alerts": len({a["id"] for s in site_reports for a in s["alerts"]}),
        },
        "rules": [rule_to_dict(r) for r in rules],
        "sites": site_reports,
        "by_day": by_day,
    }
