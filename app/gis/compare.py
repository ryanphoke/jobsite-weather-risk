"""Cross-check: NDFD rasters (sampled with GDAL) vs the NWS JSON API, site by site, day by day.

    python -m app.gis.compare          # after `python -m app.gis.pipeline --steps ndfd`

Both should describe the same forecast. Small differences are expected: the
API can lag NDFD by an issuance, it also carries QPF past day 3, and NDFD's
apparent temperature stands in for heat index.
"""

from __future__ import annotations

import argparse

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.db import init_db, make_engine
from app.forecast import summarize
from app.models import ForecastCache, Site
from app.nws import NWSClient

FIELDS = [
    ("temp_max_f", "High °F", 0),
    ("temp_min_f", "Low °F", 0),
    ("gust_mph", "Gust mph", 0),
    ("wind_mph", "Wind mph", 0),
    ("precip_in", "Rain in", 2),
]


def compare(days: int = 7) -> list[dict]:
    settings = get_settings()
    engine, factory = make_engine(settings.database_url)
    init_db(engine)
    rows = []
    with factory() as session, httpx.Client() as http:
        sites = list(session.scalars(select(Site).where(Site.active).order_by(Site.id)))
        api = NWSClient(session, http, settings).forecasts_for_sites(sites)
        for site in sites:
            cached = session.get(ForecastCache, f"ndfd/site/{site.id}")
            forecast = api.get(site.id)
            if cached is None or isinstance(forecast, Exception):
                continue
            api_days = {d.date: d for d in summarize(forecast.layers, forecast.time_zone, days)}
            for d in summarize(cached.layers, forecast.time_zone, days):
                other = api_days.get(d.date)
                if other is None:
                    continue
                row = {"site": site.name, "date": d.date.isoformat()}
                for field, _, _ in FIELDS:
                    a, b = getattr(d, field), getattr(other, field)
                    row[field] = (b, a, None if a is None or b is None else a - b)
                rows.append(row)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args()
    rows = compare(args.days)
    if not rows:
        print("Nothing to compare. Run `python -m app.gis.pipeline --steps ndfd` first.")
        return

    print(f"{'Site':32} {'Date':10} " + " ".join(f"{label:>20}" for _, label, _ in FIELDS))
    print(f"{'':32} {'':10} " + " ".join(f"{'API / NDFD':>20}" for _ in FIELDS))
    for row in rows:
        cells = []
        for field, _, digits in FIELDS:
            api, ndfd, _ = row[field]
            fmt = lambda v: "–" if v is None else f"{v:.{digits}f}"  # noqa: E731
            cells.append(f"{fmt(api) + ' / ' + fmt(ndfd):>20}")
        print(f"{row['site'][:32]:32} {row['date']:10} " + " ".join(cells))

    print("\nMean absolute difference (days where both have a value):")
    for field, label, digits in FIELDS:
        diffs = [abs(row[field][2]) for row in rows if row[field][2] is not None]
        if diffs:
            print(f"  {label:10} {sum(diffs) / len(diffs):.{digits + 1}f}  (n={len(diffs)})")


if __name__ == "__main__":
    main()
