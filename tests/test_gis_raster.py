"""Raster primitives: pixel lookup in projected grids, zonal masks, COGs, and tiles."""

import math

import pytest

pytest.importorskip("osgeo")

import numpy as np  # noqa: E402
from osgeo import gdal, ogr  # noqa: E402

from app.gis import geo  # noqa: E402
from app.gis.raster import NODATA, Grid, render_tiles, write_cog, zonal_stats, zone_pixels  # noqa: E402
from tests.gis_helpers import NDFDWindow, ndfd_srs  # noqa: E402


class FakeSite:
    def __init__(self, lat, lon, footprint=None):
        self.id, self.latitude, self.longitude, self.footprint = 1, lat, lon, footprint


def ndfd_grid(window: NDFDWindow) -> Grid:
    return Grid(window.gt, ndfd_srs().ExportToWkt(), window.size, window.size)


def test_point_lands_in_the_same_cell_as_an_independent_projection():
    window = NDFDWindow(-87.6186, 41.8864)
    rows, cols = zone_pixels(ndfd_grid(window), geo.site_shape(FakeSite(41.8864, -87.6186)))
    assert (cols[0], rows[0]) == window.local(-87.6186, 41.8864)


def test_point_outside_grid_returns_none():
    window = NDFDWindow(-87.6186, 41.8864)
    assert zone_pixels(ndfd_grid(window), geo.site_shape(FakeSite(25.76, -80.19))) is None


def test_line_footprint_touches_every_cell_along_it():
    window = NDFDWindow(-87.8, 41.8, size=40)
    line = {"type": "LineString", "coordinates": [[-88.0, 41.7], [-87.62, 41.88]]}  # ~37 km
    rows, cols = zone_pixels(ndfd_grid(window), geo.to_ogr(line))
    # A 37 km diagonal across 2.5 km cells must touch at least ~15 of them.
    assert len(rows) >= 15
    start, end = window.local(-88.0, 41.7), window.local(-87.62, 41.88)
    cells = set(zip(cols.tolist(), rows.tolist()))
    assert start in cells and end in cells


def test_buffer_is_metric_and_all_touched_catches_small_zones():
    site = FakeSite(41.8864, -87.6186)
    zone = geo.site_zone(site, 500)
    area_m2 = geo.reproject(zone, geo.WGS84, geo.CONUS_ALBERS).GetArea()
    assert area_m2 == pytest.approx(math.pi * 500**2, rel=0.02)

    # 0.01° grid: a 500 m buffer is smaller than a cell, ALL_TOUCHED still finds it.
    grid = Grid((-88.0, 0.01, 0, 42.0, 0, -0.01), geo.srs(4326).ExportToWkt(), 100, 100)
    rows, cols = zone_pixels(grid, zone)
    assert 1 <= len(rows) <= 6


def test_zonal_stats_ignores_nodata():
    values = np.array([[1, 2], [NODATA, 4]], dtype=np.float32)
    stats = zonal_stats(values, (np.array([0, 0, 1, 1]), np.array([0, 1, 0, 1])))
    assert stats == {"max": 4.0, "mean": pytest.approx(7 / 3), "min": 1.0, "count": 3}
    assert zonal_stats(values, (np.array([1]), np.array([0]))) is None


def test_write_cog_and_render_tiles(tmp_path):
    grid = Grid((-90.0, 0.05, 0, 44.0, 0, -0.05), geo.srs(4326).ExportToWkt(), 80, 80)
    values = np.zeros((80, 80), dtype=np.float32)
    values[20:60, 20:60] = 2.0  # a rain blob
    values[:5, :5] = NODATA
    cog = write_cog(tmp_path / "rain.tif", values, grid, metadata={"units": "in"})

    ds = gdal.Open(str(cog))
    assert ds.GetMetadataItem("LAYOUT", "IMAGE_STRUCTURE") == "COG"
    assert ds.GetRasterBand(1).GetNoDataValue() == NODATA
    assert ds.GetMetadataItem("units") == "in"

    stops = [(0, 255, 255, 255, 0), (1, 0, 0, 255, 200), (3, 255, 0, 0, 240)]
    result = render_tiles(cog, tmp_path / "tiles" / "rain", stops, "5-6", tmp_path / "work")
    tiles = list((tmp_path / "tiles" / "rain").rglob("*.png"))
    assert tiles and {t.parent.parent.name for t in tiles} <= {"5", "6"}
    png = gdal.Open(str(tiles[0]))
    assert png.RasterCount == 4  # RGBA: transparent where dry or no data
    west, south, east, north = result["bounds"]
    assert west == pytest.approx(-90) and north == pytest.approx(44)

    # Re-rendering swaps the pyramid in place.
    render_tiles(cog, tmp_path / "tiles" / "rain", stops, "5", tmp_path / "work")
    assert {t.parent.parent.name for t in (tmp_path / "tiles" / "rain").rglob("*.png")} == {"5"}


def test_validate_footprint_repairs_and_limits():
    bowtie = {"type": "Polygon", "coordinates": [[[-87.7, 41.8], [-87.6, 41.9], [-87.6, 41.8], [-87.7, 41.9], [-87.7, 41.8]]]}
    fixed = geo.validate_footprint(bowtie)
    assert geo.to_ogr(fixed).IsValid()

    huge = {"type": "Polygon", "coordinates": [[[-100, 30], [-90, 30], [-90, 40], [-100, 40], [-100, 30]]]}
    with pytest.raises(geo.GeometryError, match="larger"):
        geo.validate_footprint(huge)


def test_union_merges_zone_outlines():
    a = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}
    b = {"type": "Polygon", "coordinates": [[[1, 0], [2, 0], [2, 1], [1, 1], [1, 0]]]}
    merged = geo.to_ogr(geo.union([a, b]))
    assert merged.GetGeometryType() == ogr.wkbPolygon
    assert merged.GetArea() == pytest.approx(2.0)
