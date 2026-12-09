"""Synthetic NDFD and MRMS rasters, shaped like the real files, for offline GDAL tests.

NDFD fixtures are GeoTIFFs carrying the real NDFD grid definition (Lambert
Conformal Conic on a 6,371,200 m sphere, 2539.703 m cells) and the same
GRIB_* band metadata GDAL reports for the GRIB2 files. MRMS fixtures are
gzipped GeoTIFFs on the real 0.01° grid, named and organized like the S3 bucket.
"""

from __future__ import annotations

import gzip
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from osgeo import gdal, osr

# The real NDFD CONUS grid (from gdalinfo on ds.wgust.bin).
NDFD_GT = (-2764474.3507319926, 2539.703, 0.0, 3232111.7107923944, 0.0, -2539.703)
NDFD_NODATA = 9999.0


def ndfd_srs() -> osr.SpatialReference:
    ref = osr.SpatialReference()
    ref.SetProjCS("NDFD Lambert Conformal")
    ref.SetGeogCS("Sphere", "Sphere", "Sphere", 6371200.0, 0.0)
    ref.SetLCC(25.0, 25.0, 25.0, -95.0, 0.0, 0.0)
    ref.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return ref


def ndfd_cell(lon: float, lat: float) -> tuple[int, int]:
    """(col, row) of the real NDFD cell containing lon/lat, computed independently of app code."""
    lcc = ndfd_srs()
    geog = lcc.CloneGeogCS()
    geog.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    x, y, _ = osr.CoordinateTransformation(geog, lcc).TransformPoint(lon, lat)
    return math.floor((x - NDFD_GT[0]) / NDFD_GT[1]), math.floor((y - NDFD_GT[3]) / NDFD_GT[5])


class NDFDWindow:
    """A small window of the real NDFD grid, so cell indices match production."""

    def __init__(self, center_lon: float, center_lat: float, size: int = 24):
        col, row = ndfd_cell(center_lon, center_lat)
        self.col0, self.row0, self.size = col - size // 2, row - size // 2, size
        self.gt = (NDFD_GT[0] + self.col0 * NDFD_GT[1], NDFD_GT[1], 0.0, NDFD_GT[3] + self.row0 * NDFD_GT[5], 0.0, NDFD_GT[5])

    def local(self, lon: float, lat: float) -> tuple[int, int]:
        col, row = ndfd_cell(lon, lat)
        return col - self.col0, row - self.row0

    def full(self, value: float) -> np.ndarray:
        return np.full((self.size, self.size), value, dtype=np.float32)


def epoch(dt: datetime) -> str:
    return str(int(dt.replace(tzinfo=timezone.utc).timestamp()))


def write_ndfd(root: Path, period: str, element: str, unit: str, window: NDFDWindow,
               bands: list[tuple[datetime, np.ndarray]], issued: datetime) -> Path:
    path = root / period / f"ds.{element}.bin"
    path.parent.mkdir(parents=True, exist_ok=True)
    ds = gdal.GetDriverByName("GTiff").Create(str(path), window.size, window.size, len(bands), gdal.GDT_Float32)
    ds.SetGeoTransform(window.gt)
    ds.SetSpatialRef(ndfd_srs())
    for i, (valid, values) in enumerate(bands, start=1):
        band = ds.GetRasterBand(i)
        band.SetNoDataValue(NDFD_NODATA)
        band.WriteArray(values)
        band.SetMetadata({
            "GRIB_ELEMENT": element, "GRIB_UNIT": unit,
            "GRIB_VALID_TIME": epoch(valid), "GRIB_REF_TIME": epoch(issued),
        })
    ds = None
    return path


def write_mrms_hours(bucket: Path, product: str, hour_ends: list[datetime], values_for) -> None:
    """Gzipped GeoTIFFs on the MRMS 0.01° grid, laid out like s3://noaa-mrms-pds/CONUS/<product>/<day>/."""
    west, north, size = -88.5, 42.5, 150  # 1.5° x 1.5° around Chicago
    for t in hour_ends:
        folder = bucket / product / f"{t:%Y%m%d}"
        folder.mkdir(parents=True, exist_ok=True)
        tif = folder / "tmp.tif"
        ds = gdal.GetDriverByName("GTiff").Create(str(tif), size, size, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((west, 0.01, 0, north, 0, -0.01))
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(4326)
        ds.SetSpatialRef(ref)
        ds.GetRasterBand(1).WriteArray(values_for(t, size))
        ds = None
        target = folder / f"MRMS_{product}_{t:%Y%m%d-%H}0000.grib2.gz"
        target.write_bytes(gzip.compress(tif.read_bytes()))
        tif.unlink()


def hours_back(end: datetime, count: int) -> list[datetime]:
    return [end - timedelta(hours=h) for h in range(count)]
