"""GIS features: NDFD and MRMS rasters, map overlays, flood zones, alerts, and exports.

Raster and OGR features need GDAL's Python bindings (``osgeo``) and NumPy. They
ship in the Docker image (built on the official ``ghcr.io/osgeo/gdal`` image).
Without them, the core app still runs: forecasts come from the NWS JSON API, and
alert matching falls back to plain-Python point-in-polygon tests.
"""

from __future__ import annotations

import os

from app.config import Settings

try:  # pragma: no cover - depends on the environment
    import numpy  # noqa: F401
    from osgeo import gdal, ogr, osr

    gdal.UseExceptions()
    ogr.UseExceptions()
    osr.UseExceptions()
    HAS_GDAL = True
    GDAL_VERSION: str | None = gdal.__version__
except ImportError:  # pragma: no cover
    gdal = ogr = osr = None  # type: ignore[assignment]
    HAS_GDAL = False
    GDAL_VERSION = None


class GISUnavailable(RuntimeError):
    """Raised when a feature needs GDAL and it is not installed."""


def require_gdal() -> None:
    if not HAS_GDAL:
        raise GISUnavailable(
            "This feature needs GDAL. Run the app with Docker (docker compose up), "
            "which includes it, or install GDAL's Python bindings and NumPy."
        )


def configure_gdal(settings: Settings) -> None:
    """Process-wide GDAL settings for reading NOAA's public buckets and web services."""
    if not HAS_GDAL:
        return
    options = {
        # NOAA Open Data buckets are public: no AWS credentials needed.
        "AWS_NO_SIGN_REQUEST": "YES",
        # Listing a big S3 "directory" on every open is slow; we list explicitly.
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
        # FEMA's server rejects requests without a User-Agent.
        "GDAL_HTTP_USERAGENT": settings.nws_user_agent,
        "GDAL_HTTP_TIMEOUT": "90",
        "GDAL_HTTP_MAX_RETRY": "3",
        "GDAL_HTTP_RETRY_DELAY": "2",
        "GDAL_NUM_THREADS": "ALL_CPUS",
        # The GRIB driver keeps up to 100 MB of decoded bands per open file, and an NDFD
        # refresh holds 11 files open. Each band is read once, so a small cache is enough.
        "GRIB_CACHEMAX": os.environ.get("GRIB_CACHEMAX", "16"),
    }
    for key, value in options.items():
        gdal.SetConfigOption(key, value)
    # GDAL's block cache defaults to 5% of the *host's* RAM. Decoded GRIB bands fill it
    # quickly (an NDFD refresh reached 1.5 GB), so cap it to fit a small server.
    # Set GDAL_CACHEMAX (MB) in the environment to override.
    if "GDAL_CACHEMAX" not in os.environ:
        gdal.SetCacheMax(64 * 1024 * 1024)
