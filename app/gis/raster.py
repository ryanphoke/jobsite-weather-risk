"""Raster building blocks on GDAL: site-to-pixel lookup, zonal masks, COG output, and map tiles."""

from __future__ import annotations

import math
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.gis import gdal, ogr, osr, require_gdal
from app.gis.geo import WGS84, srs

NODATA = -9999.0


@dataclass
class Grid:
    """Georeferencing for a numpy array: geotransform plus CRS (WKT)."""

    geotransform: tuple
    wkt: str
    width: int
    height: int

    @classmethod
    def of(cls, ds) -> "Grid":
        return cls(ds.GetGeoTransform(), ds.GetProjection(), ds.RasterXSize, ds.RasterYSize)

    def spatial_ref(self):
        ref = osr.SpatialReference()
        ref.ImportFromWkt(self.wkt)
        ref.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        return ref

    def same_as(self, other: "Grid") -> bool:
        return (
            (self.width, self.height) == (other.width, other.height)
            and np.allclose(self.geotransform, other.geotransform)
            and self.spatial_ref().IsSame(other.spatial_ref())
        )


def _site_lonlat_srs(grid_srs):
    """CRS in which a site's lon/lat are interpreted for this grid.

    NDFD's Lambert grid is defined on a 6,371,200 m sphere, and MRMS's GRIB2
    files carry an unnamed spheroid. NWS treats a grid's own lat/lon as the
    ordinary lat/lon, so we place site coordinates directly on the grid's
    geographic CRS. That matches how the grid was built, and it avoids PROJ
    guessing a "ballpark" transformation between WGS84 and an unnamed datum.
    Grids already in EPSG:4326 use it as-is.
    """
    if grid_srs.IsGeographic():
        return grid_srs
    geog = grid_srs.CloneGeogCS()
    geog.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return geog


def _mem_vector():
    # GDAL 3.11 folded the "Memory" vector driver into "MEM"; support both.
    driver = ogr.GetDriverByName("MEM") or ogr.GetDriverByName("Memory")
    return driver.CreateDataSource("")


def zone_pixels(grid: Grid, geom_wgs84) -> tuple[np.ndarray, np.ndarray] | None:
    """Row/column indices of every cell a geometry touches (None if outside the grid).

    Points give their containing cell. Lines and polygons are burned into a mask
    with ``gdal.RasterizeLayer`` using ALL_TOUCHED, so a 500 m buffer still hits
    the 1 km or 2.5 km cells it overlaps instead of falling between cell centers.
    """
    grid_srs = grid.spatial_ref()
    geom = geom_wgs84.Clone()
    source = _site_lonlat_srs(grid_srs)
    geom.AssignSpatialReference(source)
    if not source.IsSame(grid_srs):
        geom.Transform(osr.CoordinateTransformation(source, grid_srs))

    gt = grid.geotransform
    if gt[2] != 0 or gt[4] != 0:
        raise ValueError("Rotated grids are not supported")
    minx, maxx, miny, maxy = geom.GetEnvelope()
    col0 = math.floor((minx - gt[0]) / gt[1])
    col1 = math.floor((maxx - gt[0]) / gt[1])
    row0 = math.floor((maxy - gt[3]) / gt[5])
    row1 = math.floor((miny - gt[3]) / gt[5])
    if col1 < 0 or row1 < 0 or col0 >= grid.width or row0 >= grid.height:
        return None
    col0, row0 = max(col0, 0), max(row0, 0)
    col1, row1 = min(col1, grid.width - 1), min(row1, grid.height - 1)

    if geom.GetGeometryType() in (ogr.wkbPoint, ogr.wkbPoint25D):
        return np.array([row0]), np.array([col0])

    width, height = col1 - col0 + 1, row1 - row0 + 1
    mask = gdal.GetDriverByName("MEM").Create("", width, height, 1, gdal.GDT_Byte)
    mask.SetGeoTransform((gt[0] + col0 * gt[1], gt[1], 0, gt[3] + row0 * gt[5], 0, gt[5]))
    mask.SetSpatialRef(grid_srs)
    vectors = _mem_vector()
    layer = vectors.CreateLayer("zone", srs=grid_srs, geom_type=ogr.wkbUnknown)
    feature = ogr.Feature(layer.GetLayerDefn())
    feature.SetGeometry(geom)
    layer.CreateFeature(feature)
    gdal.RasterizeLayer(mask, [1], layer, burn_values=[1], options=["ALL_TOUCHED=TRUE"])
    rows, cols = np.nonzero(mask.ReadAsArray())
    if rows.size == 0:
        return None
    return rows + row0, cols + col0


def zonal_stats(values: np.ndarray, pixels, nodata: float = NODATA) -> dict | None:
    rows, cols = pixels
    sample = values[rows, cols]
    sample = sample[(sample != nodata) & np.isfinite(sample)]
    if sample.size == 0:
        return None
    return {"max": float(sample.max()), "mean": float(sample.mean()), "min": float(sample.min()), "count": int(sample.size)}


def write_cog(path: Path, array: np.ndarray, grid: Grid, nodata: float = NODATA, metadata: dict | None = None) -> Path:
    """Write a Cloud-Optimized GeoTIFF atomically (tiled, deflate, internal overviews)."""
    require_gdal()
    path.parent.mkdir(parents=True, exist_ok=True)
    mem = gdal.GetDriverByName("MEM").Create("", grid.width, grid.height, 1, gdal.GDT_Float32)
    mem.SetGeoTransform(grid.geotransform)
    mem.SetProjection(grid.wkt)
    band = mem.GetRasterBand(1)
    band.SetNoDataValue(nodata)
    band.WriteArray(array.astype(np.float32))
    if metadata:
        mem.SetMetadata({k: str(v) for k, v in metadata.items()})
    tmp = path.with_suffix(".tmp.tif")
    gdal.Translate(
        str(tmp), mem, format="COG",
        creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=YES", "OVERVIEWS=AUTO", "BLOCKSIZE=512"],
    )
    os.replace(tmp, path)
    return path


def color_ramp_file(stops: list[tuple], path: Path) -> Path:
    """gdaldem color-relief table: 'value R G B A' lines; 'nv' = fully transparent NoData."""
    lines = ["nv 0 0 0 0"] + [" ".join(str(v) for v in stop) for stop in stops]
    path.write_text("\n".join(lines) + "\n")
    return path


def render_tiles(source: Path, out_dir: Path, stops: list[tuple], zooms: str, work_dir: Path) -> dict:
    """Continuous raster -> Web Mercator -> RGBA color relief -> XYZ PNG tiles.

    The equivalent CLI steps are ``gdalwarp -t_srs EPSG:3857``, ``gdaldem
    color-relief -alpha`` and ``gdal2tiles.py --xyz -x``.
    """
    require_gdal()
    from osgeo_utils import gdal2tiles

    work_dir.mkdir(parents=True, exist_ok=True)
    warped = work_dir / "web_mercator.tif"
    rgba = work_dir / "rgba.tif"
    ramp = color_ramp_file(stops, work_dir / "ramp.txt")

    gdal.Warp(
        str(warped), str(source), dstSRS="EPSG:3857", resampleAlg="bilinear",
        dstNodata=NODATA, multithread=True, creationOptions=["COMPRESS=DEFLATE", "TILED=YES"],
    )
    gdal.DEMProcessing(str(rgba), str(warped), "color-relief", colorFilename=str(ramp), addAlpha=True)

    staging = out_dir.with_name(out_dir.name + ".new")
    shutil.rmtree(staging, ignore_errors=True)
    # --xyz: Leaflet/Google tile numbering. -x: skip fully transparent tiles.
    # One process: gdal2tiles' multiprocessing forks, and forking from a
    # multi-threaded server (uvicorn's thread pool, GDAL's own threads) can deadlock.
    code = gdal2tiles.main(
        ["gdal2tiles", "--xyz", "-x", "-q", "-z", zooms, "-w", "none", "-r", "near",
         "--processes=1", str(rgba), str(staging)]
    )
    if code not in (0, None):
        raise RuntimeError(f"gdal2tiles failed with code {code}")

    # Swap in the new tiles so the map never sees a half-written pyramid.
    old = out_dir.with_name(out_dir.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if out_dir.exists():
        out_dir.rename(old)
    staging.rename(out_dir)
    shutil.rmtree(old, ignore_errors=True)
    for f in (warped, rgba):
        f.unlink(missing_ok=True)
    return {"bounds": lonlat_bounds(source)}


def lonlat_bounds(path: Path) -> list[float]:
    """[west, south, east, north] of a raster, in WGS84."""
    ds = gdal.Open(str(path))
    grid = Grid.of(ds)
    gt = grid.geotransform
    xs = [gt[0], gt[0] + gt[1] * grid.width]
    ys = [gt[3], gt[3] + gt[5] * grid.height]
    src = grid.spatial_ref()
    to_ll = osr.CoordinateTransformation(src, srs(WGS84))
    corners = [to_ll.TransformPoint(x, y)[:2] for x in xs for y in ys]
    lons, lats = [c[0] for c in corners], [c[1] for c in corners]
    return [round(min(lons), 4), round(min(lats), 4), round(max(lons), 4), round(max(lats), 4)]
