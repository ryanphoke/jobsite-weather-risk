"""Forecasts straight from the National Digital Forecast Database (NDFD) GRIB2 rasters.

The NWS JSON API answers one grid cell per request. NDFD is the same forecast
as whole-country rasters: a 2145 x 1377 Lambert Conformal Conic grid (2.5 km
cells on a 6,371,200 m sphere), one band per forecast hour, published in the
public ``noaa-ndfd-pds`` S3 bucket. Reading it with GDAL gives:

- **Scale:** one download serves every site, whether you have 10 or 10,000.
- **Footprints:** a pipeline or subdivision is checked against *every* cell it
  crosses (the worst cell wins), not one point.
- **Whole-map products:** peak gusts and rain totals as rasters for map overlays.

Sampled values are written in the same layer format the API returns, so the
existing daily summary and rule code is reused unchanged.

Details handled here:
- Band timing comes from GRIB metadata (``GRIB_VALID_TIME``, epoch seconds).
  For accumulations and 12-hour fields (QPF, PoP12) it marks the END of the
  period. Instantaneous fields last until the next band: hourly for days 1-3,
  6-hourly for days 4-7.
- Days 1-3 and 4-7 are separate files (``VP.001-003``, ``VP.004-007``); NDFD
  publishes QPF for days 1-3 only.
- GDAL converts GRIB units (K to °C) by default; units are checked, not assumed.
- NDFD has no heat index grid; apparent temperature (``apt``) is used instead.
  In hot weather that is the heat index.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from app.config import Settings
from app.gis import gdal, geo, require_gdal
from app.gis.raster import Grid, zone_pixels

log = logging.getLogger(__name__)

PERIODS = ("VP.001-003", "VP.004-007")  # earlier issuance first: it wins where they overlap
NDFD_NODATA = 9999.0


class NDFDError(RuntimeError):
    pass


@dataclass(frozen=True)
class Element:
    file: str  # ds.<file>.bin
    layer: str  # name in the NWS API's gridpoint layers
    grib_unit: str  # GRIB_UNIT as GDAL reports it
    uom: str  # unit code the forecast summarizer understands
    period_hours: int | None  # None = instantaneous value


ELEMENTS = (
    Element("qpf", "quantitativePrecipitation", "[kg/(m^2)]", "wmoUnit:mm", 6),
    Element("pop12", "probabilityOfPrecipitation", "[%]", "wmoUnit:percent", 12),
    Element("wspd", "windSpeed", "[m/s]", "wmoUnit:m_s-1", None),
    Element("wgust", "windGust", "[m/s]", "wmoUnit:m_s-1", None),
    Element("temp", "temperature", "[C]", "wmoUnit:degC", None),
    Element("apt", "heatIndex", "[C]", "wmoUnit:degC", None),
)


@dataclass
class BandRef:
    path: str
    index: int
    start: datetime  # naive UTC
    hours: int


@dataclass
class NDFDSample:
    site_layers: dict[int, dict] = field(default_factory=dict)
    site_cells: dict[int, int] = field(default_factory=dict)  # how many grid cells each site covers
    outside: list[int] = field(default_factory=list)  # sites off the CONUS grid
    grid: Grid | None = None
    gust_max_ms: np.ndarray | None = None
    gust_window: tuple[datetime, datetime] | None = None
    qpf_total_mm: np.ndarray | None = None
    qpf_window: tuple[datetime, datetime] | None = None
    issued: datetime | None = None


def _epoch(text: str) -> datetime:
    # "1796839200" in GDAL 3.x; older versions wrote "  1796839200 sec UTC".
    match = re.search(r"-?\d+", text or "")
    if not match:
        raise NDFDError(f"Unreadable GRIB time: {text!r}")
    return datetime.fromtimestamp(int(match.group()), timezone.utc).replace(tzinfo=None)


def _iso(start: datetime, hours: int) -> str:
    return f"{start.isoformat()}+00:00/PT{hours}H"


class NDFDArchive:
    def __init__(self, settings: Settings):
        require_gdal()
        self.root = settings.ndfd_root.rstrip("/")
        self.cache_dir = Path(settings.data_dir) / "ndfd"
        self.files: dict[tuple[str, str], Path] = {}

    def sync(self) -> dict:
        """Mirror the GRIB2 files locally, re-downloading only those NOAA has updated."""
        downloaded = 0
        self.files = {}
        for period in PERIODS:
            for element in ELEMENTS:
                remote = f"{self.root}/{period}/ds.{element.file}.bin"
                local = self.cache_dir / period / f"ds.{element.file}.bin"
                stat = gdal.VSIStatL(remote)
                if stat is None:  # e.g. QPF isn't published for days 4-7
                    local.unlink(missing_ok=True)
                    continue
                if not local.exists() or int(local.stat().st_mtime) < int(stat.mtime):
                    local.parent.mkdir(parents=True, exist_ok=True)
                    tmp = local.with_suffix(".part")
                    if gdal.CopyFile(remote, str(tmp)) not in (0, None):
                        raise NDFDError(f"Could not copy {remote}")
                    os.utime(tmp, (stat.mtime, stat.mtime))
                    os.replace(tmp, local)
                    downloaded += 1
                self.files[(period, element.file)] = local
        if not self.files:
            raise NDFDError(f"No NDFD files found under {self.root}")
        return {"files": len(self.files), "downloaded": downloaded}

    def band_refs(self, element: Element) -> list[BandRef]:
        found: dict[datetime, tuple[str, int]] = {}
        for period in PERIODS:
            path = self.files.get((period, element.file))
            if path is None:
                continue
            ds = gdal.Open(str(path))
            for index in range(1, ds.RasterCount + 1):
                meta = ds.GetRasterBand(index).GetMetadata()
                unit = meta.get("GRIB_UNIT")
                if unit != element.grib_unit:
                    raise NDFDError(
                        f"{element.file}: expected {element.grib_unit}, got {unit} "
                        "(is GRIB_NORMALIZE_UNITS turned off?)"
                    )
                valid = _epoch(meta.get("GRIB_VALID_TIME", ""))
                found.setdefault(valid, (str(path), index))

        times = sorted(found)
        refs = []
        for i, valid in enumerate(times):
            path, index = found[valid]
            if element.period_hours:
                refs.append(BandRef(path, index, valid - timedelta(hours=element.period_hours), element.period_hours))
                continue
            if i + 1 < len(times):
                gap = (times[i + 1] - valid).total_seconds() / 3600
            else:
                gap = (valid - times[i - 1]).total_seconds() / 3600 if i else 1
            refs.append(BandRef(path, index, valid, int(min(6, max(1, round(gap))))))
        return refs

    def sample(self, sites: list) -> NDFDSample:
        """Every site's forecast layers, plus whole-grid gust and rain products for overlays."""
        if not self.files:
            self.sync()
        result = NDFDSample()
        datasets: dict[str, object] = {}

        def open_ds(path: str):
            if path not in datasets:
                datasets[path] = gdal.Open(path)
            return datasets[path]

        first = open_ds(str(next(iter(self.files.values()))))
        grid = result.grid = Grid.of(first)
        for path in self.files.values():
            if not Grid.of(open_ds(str(path))).same_as(grid):
                raise NDFDError(f"{path} is on a different grid")
        datasets.clear()

        # Group sites that cover exactly the same cells, and sample each group once.
        groups: dict[tuple, list[int]] = {}
        pixels: dict[tuple, tuple[np.ndarray, np.ndarray]] = {}
        for site in sites:
            found = zone_pixels(grid, geo.site_shape(site))
            if found is None:
                result.outside.append(site.id)
                continue
            key = (tuple(found[0]), tuple(found[1]))
            groups.setdefault(key, []).append(site.id)
            pixels[key] = found
            result.site_cells[site.id] = len(found[0])

        layers: dict[tuple, dict] = {key: {} for key in groups}
        for element in ELEMENTS:
            refs = self.band_refs(element)
            if not refs:
                continue
            highs = {key: [] for key in groups}
            lows = {key: [] for key in groups}
            for ref in refs:
                band = open_ds(ref.path).GetRasterBand(ref.index)
                if element.file == "temp":
                    result.issued = max(result.issued or datetime.min, _epoch(band.GetMetadataItem("GRIB_REF_TIME") or "0"))
                values = band.ReadAsArray().astype(np.float32)
                values[values >= NDFD_NODATA - 0.5] = np.nan

                for key, (rows, cols) in pixels.items():
                    sample = values[rows, cols]
                    sample = sample[~np.isnan(sample)]
                    if sample.size == 0:
                        continue
                    valid_time = _iso(ref.start, ref.hours)
                    highs[key].append({"validTime": valid_time, "value": round(float(sample.max()), 2)})
                    lows[key].append({"validTime": valid_time, "value": round(float(sample.min()), 2)})

                end = ref.start + timedelta(hours=ref.hours)
                if element.file == "wgust":
                    result.gust_max_ms = values if result.gust_max_ms is None else np.fmax(result.gust_max_ms, values)
                    result.gust_window = (min(result.gust_window[0], ref.start), end) if result.gust_window else (ref.start, end)
                elif element.file == "qpf":
                    if result.qpf_total_mm is None:
                        result.qpf_total_mm = values.copy()
                    else:
                        both_nan = np.isnan(result.qpf_total_mm) & np.isnan(values)
                        result.qpf_total_mm = np.nansum([result.qpf_total_mm, values], axis=0)
                        result.qpf_total_mm[both_nan] = np.nan
                    result.qpf_window = (min(result.qpf_window[0], ref.start), end) if result.qpf_window else (ref.start, end)

            # Each element's files are read once: close them so GDAL frees their decoded bands
            # (keeping all 11 open held ~650 MB on a refresh).
            datasets.clear()

            for key in groups:
                if highs[key]:
                    layers[key][element.layer] = {"uom": element.uom, "values": highs[key]}
                    # For multi-cell footprints, keep the coldest cell too (freeze rules).
                    if element.file == "temp" and len(pixels[key][0]) > 1:
                        layers[key]["temperatureLow"] = {"uom": element.uom, "values": lows[key]}

        for key, site_ids in groups.items():
            for site_id in site_ids:
                result.site_layers[site_id] = layers[key]
        return result
