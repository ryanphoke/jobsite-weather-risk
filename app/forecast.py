"""Turn raw NWS gridpoint layers into one weather summary per local calendar day.

Each NWS layer is a list of ``{"validTime": "2026-12-08T12:00:00+00:00/PT6H",
"value": 2.5}`` entries in metric units. We spread every interval across its
hours, assign each hour to the site's local date, then sum (rain) or take the
max or min (wind, temperature) per day.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?)?$"
)

# NWS layer -> (summary field, unit kind, how to combine hours into a day)
LAYER_SPEC = {
    "quantitativePrecipitation": ("precip_in", "length", "sum"),
    "probabilityOfPrecipitation": ("precip_chance_pct", "percent", "max"),
    "windSpeed": ("wind_mph", "speed", "max"),
    "windGust": ("gust_mph", "speed", "max"),
    "temperature": ("temp", "temp", "minmax"),
    # Only present for site footprints sampled from NDFD: the coldest pixel each
    # hour, while "temperature" then carries the warmest pixel.
    "temperatureLow": ("temp_min_f", "temp", "min"),
    "heatIndex": ("heat_index_f", "temp", "max"),
}


def parse_duration(text: str) -> timedelta:
    match = _DURATION_RE.match(text)
    if not match:
        raise ValueError(f"Unsupported ISO 8601 duration: {text!r}")
    delta = timedelta(
        days=int(match["days"] or 0),
        hours=int(match["hours"] or 0),
        minutes=int(match["minutes"] or 0),
    )
    if delta <= timedelta(0):
        raise ValueError(f"Empty duration: {text!r}")
    return delta


def parse_valid_time(text: str) -> tuple[datetime, timedelta]:
    start_text, _, duration_text = text.partition("/")
    start = datetime.fromisoformat(start_text)
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    return start, parse_duration(duration_text or "PT1H")


def convert(value: float, uom: str | None, kind: str) -> float:
    unit = (uom or "").split(":")[-1]
    if kind == "temp":
        if unit == "degC":
            return value * 9 / 5 + 32
        if unit == "degF":
            return value
    elif kind == "speed":
        factors = {"km_h-1": 0.621371, "m_s-1": 2.236936, "kt": 1.150779, "mi_h-1": 1.0}
        if unit in factors:
            return value * factors[unit]
    elif kind == "length":
        factors = {"mm": 1 / 25.4, "m": 39.3701, "cm": 1 / 2.54, "in": 1.0}
        if unit in factors:
            return value * factors[unit]
    elif kind == "percent":
        return value
    raise ValueError(f"Unexpected unit {uom!r} for {kind}")


@dataclass
class DaySummary:
    date: date
    precip_in: float | None = None
    precip_chance_pct: float | None = None
    wind_mph: float | None = None
    gust_mph: float | None = None
    temp_max_f: float | None = None
    temp_min_f: float | None = None
    heat_index_f: float | None = None
    # Radar-observed rain ending now; only set on the first (current) day.
    observed_rain_24h_in: float | None = None
    observed_rain_72h_in: float | None = None

    def metric(self, name: str) -> float | None:
        return getattr(self, name, None)

    def to_dict(self) -> dict:
        def r(value: float | None, digits: int) -> float | None:
            return None if value is None else round(value, digits)

        return {
            "date": self.date.isoformat(),
            "precip_in": r(self.precip_in, 2),
            "precip_chance_pct": r(self.precip_chance_pct, 0),
            "wind_mph": r(self.wind_mph, 0),
            "gust_mph": r(self.gust_mph, 0),
            "temp_max_f": r(self.temp_max_f, 0),
            "temp_min_f": r(self.temp_min_f, 0),
            "heat_index_f": r(self.heat_index_f, 0),
            "observed_rain_24h_in": r(self.observed_rain_24h_in, 2),
            "observed_rain_72h_in": r(self.observed_rain_72h_in, 2),
        }


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def summarize(
    layers: dict, time_zone: str | None, days: int = 7, now: datetime | None = None
) -> list[DaySummary]:
    tz = _zone(time_zone)
    now = now or datetime.now(timezone.utc)
    first_day = now.astimezone(tz).date()
    buckets: dict[date, dict[str, float]] = {
        first_day + timedelta(days=i): {} for i in range(days)
    }

    has_low_layer = isinstance(layers.get("temperatureLow"), dict)
    for layer_name, (field_name, kind, how) in LAYER_SPEC.items():
        layer = layers.get(layer_name)
        if not isinstance(layer, dict):
            continue
        if layer_name == "temperature" and has_low_layer:
            field_name, how = "temp_max_f", "max"
        uom = layer.get("uom")
        for entry in layer.get("values") or []:
            raw = entry.get("value")
            if raw is None:
                continue
            try:
                start, duration = parse_valid_time(entry["validTime"])
                value = convert(float(raw), uom, kind)
            except (KeyError, ValueError, TypeError):
                continue
            hours = max(1, round(duration.total_seconds() / 3600))
            for h in range(hours):
                day = (start + timedelta(hours=h)).astimezone(tz).date()
                bucket = buckets.get(day)
                if bucket is None:
                    continue
                if how == "sum":
                    bucket[field_name] = bucket.get(field_name, 0.0) + value / hours
                elif how == "max":
                    bucket[field_name] = max(bucket.get(field_name, value), value)
                elif how == "min":
                    bucket[field_name] = min(bucket.get(field_name, value), value)
                else:  # minmax (temperature)
                    bucket["temp_max_f"] = max(bucket.get("temp_max_f", value), value)
                    bucket["temp_min_f"] = min(bucket.get("temp_min_f", value), value)

    summaries = []
    for day, bucket in buckets.items():
        if not bucket:
            continue
        summary = DaySummary(date=day, **bucket)
        # NWS reports heat index only when it is relevant; otherwise use the high temp.
        candidates = [v for v in (summary.heat_index_f, summary.temp_max_f) if v is not None]
        summary.heat_index_f = max(candidates) if candidates else None
        summaries.append(summary)
    return summaries
