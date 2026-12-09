"""Work windows: "Is there a dry 6-hour stretch on Thursday for the pour?"

Expands the forecast layers into hours (the same layers the daily summary uses),
marks each working hour as workable or not against the job's limits, and returns
every run of workable hours that is long enough, day by day. When a day has no
window, it says what got in the way.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone

from app.forecast import _zone, convert, parse_valid_time

# layer -> (hour field, unit kind, how overlapping values combine within an hour)
HOUR_LAYERS = {
    "quantitativePrecipitation": ("rain_in", "length", "sum"),
    "probabilityOfPrecipitation": ("rain_chance_pct", "percent", "max"),
    "windSpeed": ("wind_mph", "speed", "max"),
    "windGust": ("gust_mph", "speed", "max"),
    "temperature": ("temp_f", "temp", "max"),
    # NDFD outlines: the coldest cell, while "temperature" is then the warmest.
    "temperatureLow": ("temp_low_f", "temp", "min"),
}

REASONS = {
    "rain": "rain in the forecast",
    "rain_chance": "rain chance too high",
    "gust": "gusts too strong",
    "wind": "wind too strong",
    "cold": "too cold",
    "hot": "too hot",
    "no_data": "no forecast for those hours",
}


@dataclass(frozen=True)
class WindowCriteria:
    hours: int = 6  # how long the job needs, in consecutive hours
    start_hour: int = 7  # local working day: from 7:00...
    end_hour: int = 18  # ...until 18:00
    max_rain_chance_pct: float = 30
    max_rain_in_per_hour: float = 0.01
    max_gust_mph: float | None = 25
    max_wind_mph: float | None = None
    min_temp_f: float | None = None  # e.g. 40 for a concrete pour
    max_temp_f: float | None = None  # e.g. 90 for crew heat limits

    def to_dict(self) -> dict:
        return asdict(self)


def hourly(layers: dict, start: datetime, end: datetime) -> dict[datetime, dict[str, float]]:
    """Forecast values for each UTC hour in [start, end). Intervals are spread across their hours."""
    hours: dict[datetime, dict[str, float]] = {}
    for layer_name, (field, kind, how) in HOUR_LAYERS.items():
        layer = layers.get(layer_name)
        if not isinstance(layer, dict):
            continue
        uom = layer.get("uom")
        for entry in layer.get("values") or []:
            if entry.get("value") is None:
                continue
            try:
                t0, length = parse_valid_time(entry["validTime"])
                value = convert(float(entry["value"]), uom, kind)
            except (KeyError, ValueError, TypeError):
                continue
            n = max(1, round(length.total_seconds() / 3600))
            t0 = t0.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
            for h in range(n):
                t = t0 + timedelta(hours=h)
                if not start <= t < end:
                    continue
                slot = hours.setdefault(t, {})
                v = value / n if how == "sum" else value
                if field not in slot:
                    slot[field] = v
                elif how == "sum":
                    slot[field] += v
                elif how == "max":
                    slot[field] = max(slot[field], v)
                else:
                    slot[field] = min(slot[field], v)
    return hours


def blockers(values: dict[str, float] | None, c: WindowCriteria) -> list[str]:
    """Why an hour is not workable ([] means it is). Unknown rain counts as a blocker:
    a window is a promise that the hour is dry."""
    if not values or ("rain_chance_pct" not in values and "rain_in" not in values):
        return ["no_data"]
    found = []
    if values.get("rain_in", 0) > c.max_rain_in_per_hour:
        found.append("rain")
    if values.get("rain_chance_pct", 0) > c.max_rain_chance_pct:
        found.append("rain_chance")
    if c.max_gust_mph is not None and values.get("gust_mph", 0) > c.max_gust_mph:
        found.append("gust")
    if c.max_wind_mph is not None and values.get("wind_mph", 0) > c.max_wind_mph:
        found.append("wind")
    low = values.get("temp_low_f", values.get("temp_f"))
    if c.min_temp_f is not None and low is not None and low < c.min_temp_f:
        found.append("cold")
    if c.max_temp_f is not None and values.get("temp_f") is not None and values["temp_f"] > c.max_temp_f:
        found.append("hot")
    return found


def _summary(run: list[tuple[datetime, dict]], tz) -> dict:
    first, last = run[0][0], run[-1][0] + timedelta(hours=1)

    def worst(field, fn):
        found = [v[field] for _, v in run if field in v]
        return round(fn(found)) if found else None

    return {
        "start": first.astimezone(tz).isoformat(),
        "end": last.astimezone(tz).isoformat(),
        "hours": len(run),
        "max_rain_chance_pct": worst("rain_chance_pct", max),
        "max_gust_mph": worst("gust_mph", max),
        "temp_low_f": worst("temp_low_f", min) if any("temp_low_f" in v for _, v in run) else worst("temp_f", min),
        "temp_high_f": worst("temp_f", max),
    }


def find_windows(
    layers: dict, time_zone: str | None, criteria: WindowCriteria, days: int = 7, now: datetime | None = None
) -> list[dict]:
    """One entry per local day: its workable windows (longest first), or why there are none."""
    tz = _zone(time_zone)
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    today = now.astimezone(tz).date()
    span_start = datetime.combine(today, datetime.min.time(), tz).astimezone(timezone.utc)
    hours = hourly(layers, span_start, span_start + timedelta(days=days + 1))

    out = []
    for offset in range(days):
        day: date = today + timedelta(days=offset)
        run: list[tuple[datetime, dict]] = []
        windows, reasons, counted = [], Counter(), 0
        for local_hour in range(criteria.start_hour, criteria.end_hour + 1):
            t = None
            if local_hour < criteria.end_hour:
                t = datetime.combine(day, datetime.min.time(), tz).replace(hour=local_hour).astimezone(timezone.utc)
                if t < now.replace(minute=0, second=0, microsecond=0):
                    continue  # already past
                counted += 1
                values = hours.get(t)
                why = blockers(values, criteria)
                if not why:
                    run.append((t, values))
                    continue
                reasons.update(why)
            if len(run) >= criteria.hours:  # a blocked hour, or the end of the working day, closes the run
                windows.append(_summary(run, tz))
            run = []
        if not counted:
            continue  # the working day is already over
        windows.sort(key=lambda w: -w["hours"])
        entry = {"date": day.isoformat(), "windows": windows}
        if not windows:
            entry["blocked_by"] = [REASONS[r] for r, _ in reasons.most_common(2)] or ["not enough working hours left"]
        out.append(entry)
    return out
