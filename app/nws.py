"""National Weather Service (api.weather.gov) client with database caching.

The NWS forecast is organized by grid cell (about 2.5 km square). Getting a
forecast takes two calls:

1. ``/points/{lat},{lon}`` tells us which grid cell covers the site.
   Cached indefinitely in ``nws_points``.
2. ``/gridpoints/{office}/{x},{y}`` returns the raw hourly forecast layers.
   Cached per grid cell in ``nws_forecasts`` for ``forecast_ttl_minutes``.

Sites that share a grid cell share one forecast download. If NWS is down
and a cached copy exists, the stale copy is used and flagged.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable

import httpx
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import utcnow
from app.models import ForecastCache, GridPoint, Site

BASE_URL = "https://api.weather.gov"

# Only the layers the risk rules use are cached; the full response is large.
LAYERS = (
    "temperature",
    "heatIndex",
    "windSpeed",
    "windGust",
    "quantitativePrecipitation",
    "probabilityOfPrecipitation",
)


class NWSError(Exception):
    pass


class OutsideCoverage(NWSError):
    """NWS has no forecast for this location (e.g. outside the U.S.)."""


@dataclass
class SiteForecast:
    grid_key: str
    time_zone: str
    layers: dict
    fetched_at: datetime
    stale: bool
    source: str = "nws-api"  # or "ndfd"


def _zone_code(url: str | None) -> str | None:
    # ".../zones/forecast/ILZ104" -> "ILZ104"
    return url.rstrip("/").rsplit("/", 1)[-1] if url else None


def point_key(lat: float, lon: float) -> str:
    # NWS accepts at most 4 decimal places (about 11 m), and redirects otherwise.
    return f"{lat:.4f},{lon:.4f}"


class NWSClient:
    def __init__(self, session: Session, http: httpx.Client, settings: Settings):
        self.session = session
        self.http = http
        self.settings = settings
        self.ttl = timedelta(minutes=settings.forecast_ttl_minutes)

    # -- HTTP ---------------------------------------------------------------

    def _get_json(self, url: str) -> dict:
        headers = {
            "User-Agent": self.settings.nws_user_agent,
            "Accept": "application/geo+json",
        }
        last_error: NWSError | None = None
        for attempt in range(3):
            if attempt:
                time.sleep(self.settings.nws_retry_delay * attempt)
            try:
                response = self.http.get(url, headers=headers, timeout=30, follow_redirects=True)
            except httpx.HTTPError as exc:
                last_error = NWSError(f"Could not reach NWS: {exc}")
                continue
            if response.status_code == 404:
                raise OutsideCoverage("NWS has no forecast for this location (outside U.S. coverage?)")
            if response.status_code == 429 or response.status_code >= 500:
                # NWS gridpoint endpoints return occasional 500/503s; retrying usually works.
                last_error = NWSError(f"NWS returned HTTP {response.status_code}")
                continue
            if response.status_code >= 400:
                raise NWSError(f"NWS returned HTTP {response.status_code}: {response.text[:200]}")
            try:
                return response.json()
            except ValueError as exc:
                raise NWSError("NWS returned invalid JSON") from exc
        assert last_error is not None
        raise last_error

    def _fetch_many(self, urls: dict[str, str]) -> dict[str, dict | Exception]:
        """Fetch several URLs in parallel; returns key -> JSON or the exception."""

        def fetch(item: tuple[str, str]) -> tuple[str, dict | Exception]:
            key, url = item
            try:
                return key, self._get_json(url)
            except NWSError as exc:
                return key, exc

        if len(urls) <= 1:
            return dict(map(fetch, urls.items()))
        with ThreadPoolExecutor(max_workers=self.settings.nws_max_workers) as pool:
            return dict(pool.map(fetch, urls.items()))

    # -- Caching ------------------------------------------------------------

    def _store_point(self, key: str, payload: dict) -> GridPoint:
        try:
            props = payload["properties"]
            grid = GridPoint(
                key=key,
                grid_id=props["gridId"],
                grid_x=int(props["gridX"]),
                grid_y=int(props["gridY"]),
                time_zone=props.get("timeZone") or "UTC",
                forecast_grid_data_url=props["forecastGridData"],
                forecast_zone=_zone_code(props.get("forecastZone")),
                county_zone=_zone_code(props.get("county")),
                fetched_at=utcnow(),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise NWSError("Unexpected response from NWS /points") from exc
        return self.session.merge(grid)

    def _store_forecast(self, grid_key: str, payload: dict) -> ForecastCache:
        props = payload.get("properties") or {}
        layers = {name: props[name] for name in LAYERS if isinstance(props.get(name), dict)}
        if not layers:
            raise NWSError("NWS gridpoint response had no forecast data")
        row = ForecastCache(
            grid_key=grid_key,
            layers=layers,
            update_time=props.get("updateTime"),
            fetched_at=utcnow(),
        )
        return self.session.merge(row)

    def _is_fresh(self, row: ForecastCache) -> bool:
        return utcnow() - row.fetched_at < self.ttl

    # -- Public API ---------------------------------------------------------

    def resolve_points(self, sites: Iterable[Site]) -> dict[int, GridPoint | Exception]:
        """Site -> NWS grid cell, time zone, and alert zones (cached indefinitely)."""
        sites = list(sites)
        keys = {site.id: point_key(site.latitude, site.longitude) for site in sites}
        grids: dict[str, GridPoint | Exception] = {}
        missing: dict[str, str] = {}
        for key in set(keys.values()):
            cached = self.session.get(GridPoint, key)
            # Rows cached before zone codes were stored are refreshed once.
            if cached is not None and cached.forecast_zone is not None:
                grids[key] = cached
            else:
                missing[key] = f"{BASE_URL}/points/{key}"
        for key, result in self._fetch_many(missing).items():
            if isinstance(result, Exception):
                grids[key] = result
            else:
                try:
                    grids[key] = self._store_point(key, result)
                except NWSError as exc:
                    grids[key] = exc
        if missing:
            self.session.commit()
        return {site.id: grids[keys[site.id]] for site in sites}

    def forecasts_for_sites(self, sites: Iterable[Site]) -> dict[int, SiteForecast | Exception]:
        sites = list(sites)

        # Step 1: resolve each distinct coordinate to a grid cell.
        by_site = self.resolve_points(sites)
        keys = {site.id: point_key(site.latitude, site.longitude) for site in sites}
        grids = {keys[sid]: grid for sid, grid in by_site.items()}

        # Step 2: one forecast per distinct grid cell, from cache when fresh.
        cells = {g.grid_key: g for g in grids.values() if isinstance(g, GridPoint)}
        cached_rows = {gk: self.session.get(ForecastCache, gk) for gk in cells}
        to_fetch = {
            gk: cell.forecast_grid_data_url
            for gk, cell in cells.items()
            if cached_rows[gk] is None or not self._is_fresh(cached_rows[gk])
        }
        fetched = self._fetch_many(to_fetch)

        forecasts: dict[str, tuple[ForecastCache, bool] | Exception] = {}
        for gk in cells:
            row = cached_rows[gk]
            if gk not in fetched:
                forecasts[gk] = (row, False)
                continue
            result = fetched[gk]
            if not isinstance(result, Exception):
                try:
                    forecasts[gk] = (self._store_forecast(gk, result), False)
                    continue
                except NWSError as exc:
                    result = exc
            # Download failed: fall back to the last good copy if we have one.
            forecasts[gk] = (row, True) if row is not None else result
        self.session.commit()

        results: dict[int, SiteForecast | Exception] = {}
        for site in sites:
            grid = grids[keys[site.id]]
            if isinstance(grid, Exception):
                results[site.id] = grid
                continue
            forecast = forecasts[grid.grid_key]
            if isinstance(forecast, Exception):
                results[site.id] = forecast
                continue
            row, stale = forecast
            results[site.id] = SiteForecast(
                grid_key=grid.grid_key,
                time_zone=grid.time_zone,
                layers=row.layers,
                fetched_at=row.fetched_at,
                stale=stale,
            )
        return results
