"""Risk rules: compare each site's daily forecast against configurable thresholds."""

from __future__ import annotations

import operator as op
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.forecast import DaySummary, summarize
from app.models import RiskRule, Site
from app.nws import NWSClient

# metric key -> (plain-English label, unit, decimals when displayed)
METRICS: dict[str, tuple[str, str, int]] = {
    "precip_in": ("Rainfall", "in", 2),
    "precip_chance_pct": ("Chance of rain", "%", 0),
    "wind_mph": ("Sustained wind", "mph", 0),
    "gust_mph": ("Wind gusts", "mph", 0),
    "heat_index_f": ("Heat index", "°F", 0),
    "temp_max_f": ("High temperature", "°F", 0),
    "temp_min_f": ("Low temperature", "°F", 0),
}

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


def seed_default_rules(session: Session) -> int:
    if session.scalar(select(RiskRule.id).limit(1)) is not None:
        return 0
    session.add_all(RiskRule(**rule) for rule in DEFAULT_RULES)
    session.commit()
    return len(DEFAULT_RULES)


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

    @property
    def message(self) -> str:
        label = METRICS[self.metric][0]
        return (
            f"{label} {format_value(self.metric, self.value)} "
            f"(limit {self.operator} {format_value(self.metric, self.threshold)})"
        )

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
    }


def site_to_dict(site: Site) -> dict:
    return {
        "id": site.id,
        "name": site.name,
        "address": site.address,
        "latitude": site.latitude,
        "longitude": site.longitude,
        "notes": site.notes,
    }


def build_risk_report(
    session: Session,
    nws: NWSClient,
    days: int = 7,
    now: datetime | None = None,
    sites: list[Site] | None = None,
) -> dict:
    """Evaluate every active site against every enabled rule for the coming days."""
    now = now or datetime.now(timezone.utc)
    if sites is None:
        sites = list(session.scalars(select(Site).where(Site.active).order_by(Site.name)))
    rules = list(session.scalars(select(RiskRule).where(RiskRule.enabled).order_by(RiskRule.id)))
    forecasts = nws.forecasts_for_sites(sites) if sites else {}

    site_reports = []
    for site in sites:
        entry = site_to_dict(site) | {
            "level": "none",
            "error": None,
            "stale": False,
            "forecast_fetched_at": None,
            "days": [],
        }
        forecast = forecasts.get(site.id)
        if forecast is None or isinstance(forecast, Exception):
            entry["level"] = "unavailable"
            entry["error"] = str(forecast) if forecast else "No forecast"
            site_reports.append(entry)
            continue

        entry["stale"] = forecast.stale
        entry["forecast_fetched_at"] = forecast.fetched_at.isoformat() + "Z"
        for day in summarize(forecast.layers, forecast.time_zone, days, now):
            hits = evaluate_day(day, rules)
            entry["days"].append(
                {
                    "date": day.date.isoformat(),
                    "level": worst_level(h.severity for h in hits),
                    "hits": [h.to_dict() for h in hits],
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
        "summary": {
            "sites_total": len(site_reports),
            "sites_at_risk": counts["watch"] + counts["warning"],
            "warning": counts["warning"],
            "watch": counts["watch"],
            "clear": counts["none"],
            "unavailable": counts["unavailable"],
        },
        "rules": [rule_to_dict(r) for r in rules],
        "sites": site_reports,
        "by_day": by_day,
    }
