"""Observed rainfall from NOAA MRMS (Multi-Radar/Multi-Sensor) radar + gauge estimates.

Source: hourly gzipped GRIB2 files in the public ``noaa-mrms-pds`` S3 bucket,
on a 0.01° (~1 km) lat/lon grid covering CONUS (7000 x 3500 cells).

Pipeline:
1. **Ingest.** Read each new hour straight from S3 through GDAL's virtual file
   systems (``/vsigzip//vsis3/...``): no download step, no temp ``.gz`` files.
   ``gdal.Translate`` stamps EPSG:4326, marks the -3 "no radar coverage" value
   as NoData, optionally clips to a bounding box, and writes a small
   compressed GeoTIFF to a local hourly cache. Later runs only fetch new hours.
2. **Accumulate.** ``gdal.BuildVRT(separate=True)`` stacks the cached hours
   into one virtual multi-band raster (no pixels copied), which is summed band
   by band into 24 h and 72 h totals. Windows are flexible because they're
   built from hours, not fixed products.
3. **Zonal statistics.** Each site's buffer or outline is rasterized onto the
   grid (ALL_TOUCHED) and the max and mean rainfall inside it are recorded.
4. **Publish.** The 72 h total becomes a Cloud-Optimized GeoTIFF and a map overlay.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from app.config import Settings
from app.db import utcnow
from app.gis import gdal, require_gdal
from app.gis.raster import NODATA, Grid

log = logging.getLogger(__name__)

FILE_RE = re.compile(r"_(\d{8}-\d{2})0000\.grib2\.gz$")
MRMS_NO_COVERAGE = -3.0


@dataclass
class Accumulation:
    hours: int
    start: datetime  # beginning of the first hour (UTC, naive)
    end: datetime  # end of the last hour
    hours_used: int
    array: np.ndarray  # mm, NODATA where no hour had radar coverage
    grid: Grid

    @property
    def complete(self) -> bool:
        return self.hours_used == self.hours


def parse_bbox(text: str | None) -> list[float] | None:
    if not text:
        return None
    values = [float(v) for v in text.split(",")]
    if len(values) != 4 or values[0] >= values[2] or values[1] >= values[3]:
        raise ValueError("MRMS_BBOX must be 'minlon,minlat,maxlon,maxlat'")
    return values


class MRMSArchive:
    def __init__(self, settings: Settings):
        require_gdal()
        self.source = f"{settings.mrms_root.rstrip('/')}/{settings.mrms_product}"
        self.cache_dir = Path(settings.data_dir) / "mrms" / "hourly"
        self.bbox = parse_bbox(settings.mrms_bbox)

    # -- Listing -------------------------------------------------------------------

    def _list_day(self, day: datetime) -> dict[datetime, str]:
        folder = f"{self.source}/{day:%Y%m%d}"
        found = {}
        for name in gdal.ReadDir(folder) or []:
            match = FILE_RE.search(name)
            if match:
                # MRMS stamps an accumulation with its END time.
                found[datetime.strptime(match.group(1), "%Y%m%d-%H")] = f"{folder}/{name}"
        return found

    def available(self, hours: int, now: datetime | None = None) -> dict[datetime, str]:
        """Hour-end time -> remote path, for the most recent `hours` hours that exist."""
        now = now or utcnow()
        found: dict[datetime, str] = {}
        days_back = hours // 24 + 2  # Pass 2 runs ~2 hours behind real time
        for offset in range(days_back, -1, -1):
            found.update(self._list_day(now - timedelta(days=offset)))
        if not found:
            return {}
        latest = max(found)
        wanted = {latest - timedelta(hours=h) for h in range(hours)}
        return {t: p for t, p in found.items() if t in wanted}

    # -- Ingest --------------------------------------------------------------------

    def _cache_path(self, hour_end: datetime) -> Path:
        return self.cache_dir / f"{hour_end:%Y%m%d-%H}.tif"

    def _fetch_hour(self, remote: str, target: Path) -> None:
        options = {
            "format": "GTiff",
            "outputSRS": "EPSG:4326",  # replace the GRIB's unnamed spheroid
            "noData": MRMS_NO_COVERAGE,
            "outputType": gdal.GDT_Float32,
            "creationOptions": ["COMPRESS=DEFLATE", "PREDICTOR=3", "TILED=YES"],
        }
        if self.bbox:
            minx, miny, maxx, maxy = self.bbox
            options["projWin"] = [minx, maxy, maxx, miny]
        tmp = target.with_suffix(".part.tif")
        gdal.Translate(str(tmp), f"/vsigzip/{remote}", **options)
        os.replace(tmp, target)

    def ingest(self, hours: int = 72, now: datetime | None = None) -> dict:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        remote = self.available(hours, now)
        fetched = 0
        for hour_end, path in sorted(remote.items()):
            target = self._cache_path(hour_end)
            if not target.exists():
                self._fetch_hour(path, target)
                fetched += 1
        # Drop cached hours we no longer need.
        if remote:
            oldest = min(remote) - timedelta(hours=24)
            for f in self.cache_dir.glob("*.tif"):
                try:
                    stamp = datetime.strptime(f.stem, "%Y%m%d-%H")
                except ValueError:
                    continue
                if stamp < oldest:
                    f.unlink(missing_ok=True)
        return {
            "latest_hour": max(remote).isoformat() + "Z" if remote else None,
            "hours_available": len(remote),
            "hours_fetched": fetched,
        }

    # -- Accumulate ----------------------------------------------------------------

    def cached_hours(self) -> list[datetime]:
        out = []
        for f in self.cache_dir.glob("*.tif"):
            try:
                out.append(datetime.strptime(f.stem, "%Y%m%d-%H"))
            except ValueError:
                pass
        return sorted(out)

    def accumulate(self, hours: int, end: datetime | None = None) -> Accumulation | None:
        cached = self.cached_hours()
        if not cached:
            return None
        end = end or cached[-1]
        window = [end - timedelta(hours=h) for h in range(hours)]
        paths = [str(self._cache_path(t)) for t in sorted(window) if self._cache_path(t).exists()]
        if not paths:
            return None

        vrt_path = f"/vsimem/mrms_{hours}h.vrt"
        stack = gdal.BuildVRT(vrt_path, paths, separate=True)
        try:
            grid = Grid.of(stack)
            # A CONUS hour is 7000x3500 cells (98 MB as float32): reuse one read buffer and
            # add in place, so memory stays flat however many hours are summed.
            shape = (grid.height, grid.width)
            total = np.zeros(shape, dtype=np.float32)
            covered = np.zeros(shape, dtype=bool)
            values = np.empty(shape, dtype=np.float32)
            ok = np.empty(shape, dtype=bool)
            for i in range(1, stack.RasterCount + 1):
                stack.GetRasterBand(i).ReadAsArray(buf_obj=values)
                np.greater_equal(values, 0, out=ok)  # -3 (no coverage) and any other negative flag
                np.add(total, values, out=total, where=ok)
                covered |= ok
            del values, ok
        finally:
            stack = None
            gdal.Unlink(vrt_path)
        total[~covered] = NODATA
        return Accumulation(
            hours=hours,
            start=end - timedelta(hours=hours),
            end=end,
            hours_used=len(paths),
            array=total,
            grid=grid,
        )
