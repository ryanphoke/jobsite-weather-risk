"""Vector geometry with OGR/OSR, plus plain-Python fallbacks for when GDAL isn't installed.

Distances and areas are computed in EPSG:5070 (NAD83 / Conus Albers, an
equal-area projection in meters), never in degrees.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, Iterable

from app.gis import HAS_GDAL, ogr, osr

WGS84 = 4326
CONUS_ALBERS = 5070
FOOTPRINT_TYPES = {"Polygon", "MultiPolygon", "LineString", "MultiLineString"}
MAX_FOOTPRINT_KM2 = 2500
MAX_FOOTPRINT_KM = 500


class GeometryError(ValueError):
    pass


# -- OGR / OSR -------------------------------------------------------------------

@lru_cache(maxsize=None)
def srs(epsg: int):
    ref = osr.SpatialReference()
    ref.ImportFromEPSG(epsg)
    # GDAL 3 follows the EPSG axis order (lat, lon for 4326). We always pass
    # x=lon, y=lat, so ask for the traditional GIS order explicitly.
    ref.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return ref


@lru_cache(maxsize=None)
def _transform(src: int, dst: int):
    return osr.CoordinateTransformation(srs(src), srs(dst))


def to_ogr(geojson: dict):
    geom = ogr.CreateGeometryFromJson(json.dumps(geojson))
    if geom is None:
        raise GeometryError("Not a valid GeoJSON geometry")
    geom.AssignSpatialReference(srs(WGS84))
    return geom


def to_geojson(geom) -> dict:
    return json.loads(geom.ExportToJson(["COORDINATE_PRECISION=6"]))


def reproject(geom, src: int, dst: int):
    out = geom.Clone()
    out.Transform(_transform(src, dst))
    out.AssignSpatialReference(srs(dst))
    return out


def site_shape(site):
    """The site's outline if it has one, otherwise its point (WGS84 OGR geometry)."""
    if site.footprint:
        return to_ogr(site.footprint)
    point = ogr.Geometry(ogr.wkbPoint)
    point.AddPoint_2D(site.longitude, site.latitude)
    point.AssignSpatialReference(srs(WGS84))
    return point


def site_zone(site, buffer_m: float):
    """Area used for zonal statistics: the outline, or a buffer around a point or line."""
    shape = site_shape(site)
    if shape.GetGeometryType() in (ogr.wkbPolygon, ogr.wkbMultiPolygon) and buffer_m <= 0:
        return shape
    projected = reproject(shape, WGS84, CONUS_ALBERS)
    if shape.GetGeometryType() in (ogr.wkbPolygon, ogr.wkbMultiPolygon):
        zone = projected  # an outline is already the area of interest
    else:
        zone = projected.Buffer(max(buffer_m, 1.0), 16)
    return reproject(zone, CONUS_ALBERS, WGS84)


def simplify(geojson: dict, tolerance_deg: float = 0.002) -> dict:
    """Topology-preserving simplification for storing and drawing big outlines."""
    if not HAS_GDAL:
        return geojson
    geom = to_ogr(geojson).SimplifyPreserveTopology(tolerance_deg)
    return to_geojson(geom)


def union(geometries: Iterable[dict]) -> dict | None:
    geoms = [g for g in geometries if g]
    if not geoms:
        return None
    if not HAS_GDAL:
        return {"type": "GeometryCollection", "geometries": geoms}
    multi = ogr.Geometry(ogr.wkbGeometryCollection)
    for g in geoms:
        geom = to_ogr(g)
        if not geom.IsValid():
            geom = geom.MakeValid()
        multi.AddGeometry(geom)
    # UnaryUnion (GDAL 3.7+) dissolves shared borders between adjacent zones.
    return to_geojson(multi.UnaryUnion() if multi.GetGeometryCount() > 1 else multi.GetGeometryRef(0))


# -- Validation ----------------------------------------------------------------------

def _check_positions(coords: Any, depth: int) -> None:
    if depth == 0:
        if not (isinstance(coords, (list, tuple)) and len(coords) >= 2):
            raise GeometryError("Each position must be [longitude, latitude]")
        lon, lat = coords[0], coords[1]
        if not all(isinstance(v, (int, float)) for v in (lon, lat)):
            raise GeometryError("Coordinates must be numbers")
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise GeometryError("Coordinates must be [longitude, latitude] in degrees")
        return
    if not isinstance(coords, list) or not coords:
        raise GeometryError("Empty or malformed coordinates")
    for item in coords:
        _check_positions(item, depth - 1)


def validate_footprint(geojson: dict) -> dict:
    """Check a footprint's structure and size; repair self-intersections when GDAL is available."""
    gtype = geojson.get("type") if isinstance(geojson, dict) else None
    if gtype not in FOOTPRINT_TYPES:
        raise GeometryError(f"Footprint must be one of {sorted(FOOTPRINT_TYPES)} (GeoJSON geometry)")
    depth = {"LineString": 1, "MultiLineString": 2, "Polygon": 2, "MultiPolygon": 3}[gtype]
    _check_positions(geojson.get("coordinates"), depth)
    if gtype == "Polygon":
        for ring in geojson["coordinates"]:
            if len(ring) < 4 or ring[0] != ring[-1]:
                raise GeometryError("Polygon rings need 4+ positions and must be closed")
    if not HAS_GDAL:
        return geojson

    geom = to_ogr(geojson)
    if not geom.IsValid():
        geom = geom.MakeValid()
        if not geom.IsValid():
            raise GeometryError("Footprint geometry is invalid and could not be repaired")
    projected = reproject(geom, WGS84, CONUS_ALBERS)
    if projected.GetDimension() == 2 and projected.GetArea() / 1e6 > MAX_FOOTPRINT_KM2:
        raise GeometryError(f"Footprint is larger than {MAX_FOOTPRINT_KM2} km²")
    if projected.GetDimension() == 1 and projected.Length() / 1e3 > MAX_FOOTPRINT_KM:
        raise GeometryError(f"Footprint is longer than {MAX_FOOTPRINT_KM} km")
    return to_geojson(geom)


def representative_point(geojson: dict) -> tuple[float, float]:
    """(lat, lon) guaranteed to lie on the footprint (for the NWS /points lookup and map pin)."""
    if HAS_GDAL:
        geom = to_ogr(geojson)
        if geom.GetGeometryType() == ogr.wkbLineString:
            # Halfway along the route, measured in meters.
            projected = reproject(geom, WGS84, CONUS_ALBERS)
            point = reproject(projected.Value(projected.Length() / 2), CONUS_ALBERS, WGS84)
        else:
            point = geom.PointOnSurface()
        return point.GetY(), point.GetX()
    positions = list(_iter_positions(geojson["coordinates"]))
    return (
        sum(p[1] for p in positions) / len(positions),
        sum(p[0] for p in positions) / len(positions),
    )


def _iter_positions(coords):
    if coords and isinstance(coords[0], (int, float)):
        yield coords
    else:
        for item in coords:
            yield from _iter_positions(item)


# -- Point in polygon (pure Python fallback) ---------------------------------------

def _ring_contains(ring: list, x: float, y: float) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def point_in_geometry(lon: float, lat: float, geojson: dict | None) -> bool:
    if not geojson:
        return False
    gtype = geojson.get("type")
    if gtype == "Polygon":
        rings = geojson["coordinates"]
        return bool(rings) and _ring_contains(rings[0], lon, lat) and not any(
            _ring_contains(hole, lon, lat) for hole in rings[1:]
        )
    if gtype == "MultiPolygon":
        return any(point_in_geometry(lon, lat, {"type": "Polygon", "coordinates": p}) for p in geojson["coordinates"])
    if gtype == "GeometryCollection":
        return any(point_in_geometry(lon, lat, g) for g in geojson.get("geometries", []))
    if gtype == "Feature":
        return point_in_geometry(lon, lat, geojson.get("geometry"))
    return False


def intersects(geojson: dict | None, site) -> bool:
    """Does an alert polygon touch the site (its outline if it has one)?"""
    if not geojson:
        return False
    if HAS_GDAL:
        try:
            area = to_ogr(geojson)
            if not area.IsValid():
                area = area.MakeValid()
            return area.Intersects(site_shape(site))
        except Exception:  # malformed polygon from upstream: fall back below
            pass
    return point_in_geometry(site.longitude, site.latitude, geojson)
