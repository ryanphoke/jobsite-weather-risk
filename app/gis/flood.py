"""FEMA flood zones for each site, from the National Flood Hazard Layer (NFHL).

FEMA publishes the NFHL as an ArcGIS REST service. OGR's ESRIJSON driver reads
a query response directly, so there's no ArcGIS client library. We ask for flood
polygons around the site, intersect them with the site's buffer or outline,
and keep the most hazardous zone touching it, plus nearby polygons for the map.

A point site is tested at its location; an outlined site (subdivision,
corridor) counts if any part of it touches the zone.

Zones in the Special Flood Hazard Area (the "100-year floodplain": A, AE, AH,
AO, AR, A99, V, VE) turn rain "watch" days into "warning" days at that site.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from urllib.parse import urlencode

from app.config import Settings
from app.gis import gdal, geo, ogr, require_gdal

log = logging.getLogger(__name__)

SFHA_ZONES = {"A", "AE", "AH", "AO", "AR", "A99", "V", "VE"}
DISPLAY_MARGIN_DEG = 0.01  # also fetch flood areas ~1 km around the site for context
# A point site is judged at the point itself, allowing for geocoding error. (The
# 500 m buffer used for radar rain would flag downtown sites as "coastal" just
# because the lake is a few blocks away.) Outlined sites use their outline.
POINT_TOLERANCE_M = 30


def zone_rank(zone: str | None, subtype: str | None) -> int:
    zone = (zone or "").upper()
    if zone in {"V", "VE"}:
        return 5
    if zone in SFHA_ZONES:
        return 4
    if zone == "X" and "0.2 PCT" in (subtype or "").upper():
        return 2  # 500-year floodplain
    if zone in {"X", "D"}:
        return 1
    return 0


@dataclass
class FloodResult:
    zone: str | None
    subtype: str | None
    sfha: bool
    geojson: dict | None  # FeatureCollection of nearby flood polygons


def nfhl_query_url(base_url: str, envelope: tuple[float, float, float, float]) -> str:
    minx, maxx, miny, maxy = envelope
    params = {
        "geometry": f"{minx},{miny},{maxx},{maxy}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": 4326,
        "outSR": 4326,
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "FLD_ZONE,ZONE_SUBTY,SFHA_TF",
        "returnGeometry": "true",
        # Let the server generalize vertices (~5 m): some NFHL polygons have 15,000+.
        "maxAllowableOffset": 0.00005,
        "f": "json",
    }
    return f"{base_url}?{urlencode(params)}"


def _open_with_retry(path: str, attempts: int):
    """FEMA's server drops some connections outright (TLS resets), which GDAL's
    HTTP retry doesn't cover, so retry here with backoff."""
    for attempt in range(1, attempts + 1):
        try:
            return gdal.OpenEx(path, gdal.OF_VECTOR)
        except RuntimeError as exc:
            if attempt == attempts:
                raise
            log.info("FEMA NFHL attempt %d failed (%s); retrying", attempt, exc)
            time.sleep(2 * attempt)


def lookup_flood_zone(site, settings: Settings, source: str | None = None) -> FloodResult:
    """`source` overrides the FEMA query (any path OGR can open as ESRI JSON); used in tests."""
    require_gdal()
    zone = geo.site_zone(site, 0 if site.footprint else POINT_TOLERANCE_M)
    minx, maxx, miny, maxy = zone.GetEnvelope()
    m = DISPLAY_MARGIN_DEG
    display_env = (minx - m, maxx + m, miny - m, maxy + m)

    url = source or nfhl_query_url(settings.fema_nfhl_url, display_env)
    ds = _open_with_retry(f"ESRIJSON:{url}", attempts=1 if source else 4)
    layer = ds.GetLayer(0)

    box = ogr.CreateGeometryFromWkt(
        f"POLYGON(({display_env[0]} {display_env[2]},{display_env[1]} {display_env[2]},"
        f"{display_env[1]} {display_env[3]},{display_env[0]} {display_env[3]},{display_env[0]} {display_env[2]}))"
    )
    best: tuple[int, str | None, str | None, bool] = (-1, None, None, False)
    features = []
    # NFHL polygons are big and sometimes self-intersecting. We repair them
    # (MakeValid), so GDAL/GEOS warnings about them are only log noise.
    with gdal.quiet_errors():
        for feature in layer:
            geom = feature.GetGeometryRef()
            if geom is None:
                continue
            geom = geom.Clone()
            if not geom.IsValid():
                geom = geom.MakeValid()
            zone_code = feature.GetField("FLD_ZONE")
            subtype = feature.GetField("ZONE_SUBTY")
            sfha = (feature.GetField("SFHA_TF") or "").upper() == "T" or (zone_code or "").upper() in SFHA_ZONES

            geom.AssignSpatialReference(zone.GetSpatialReference())
            if geom.Intersects(zone):
                rank = zone_rank(zone_code, subtype)
                if rank > best[0]:
                    best = (rank, zone_code, subtype, sfha)

            clipped = geom.Intersection(box)
            if clipped is not None and not clipped.IsEmpty():
                features.append(
                    {
                        "type": "Feature",
                        "geometry": geo.to_geojson(clipped.SimplifyPreserveTopology(0.00005)),
                        "properties": {"zone": zone_code, "subtype": subtype, "sfha": sfha},
                    }
                )

    _, zone_code, subtype, sfha = best
    return FloodResult(
        zone=zone_code,
        subtype=subtype,
        sfha=sfha,
        geojson={"type": "FeatureCollection", "features": features} if features else None,
    )
