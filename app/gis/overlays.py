"""Map overlays: weather rasters published as a COG plus XYZ tiles for Leaflet."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from app.config import Settings
from app.db import utcnow

if TYPE_CHECKING:  # numpy/GDAL are only needed to build overlays, not to list them
    import numpy as np

    from app.gis.raster import Grid

# value (in display units), R, G, B, alpha. Below the first stop is transparent.
RAIN_STOPS = [
    (0, 255, 255, 255, 0),
    (0.05, 199, 233, 192, 140),
    (0.25, 116, 196, 118, 185),
    (0.5, 35, 139, 69, 205),
    (1.0, 254, 217, 118, 215),
    (2.0, 253, 141, 60, 225),
    (3.0, 227, 26, 28, 235),
    (5.0, 128, 0, 38, 240),
]
# Transparent below 25 mph: a week's peak gust is breezy almost everywhere,
# so only winds that matter for cranes, lifts, and tents get color.
GUST_STOPS = [
    (0, 255, 255, 255, 0),
    (25, 255, 255, 204, 0),
    (35, 254, 217, 118, 140),
    (45, 253, 141, 60, 190),
    (55, 240, 59, 32, 215),
    (65, 189, 0, 38, 235),
    (80, 103, 0, 13, 245),
]

OVERLAYS = {
    "observed-rain-72h": {
        "title": "Observed rain, past 72 hours",
        "units": "in",
        "stops": RAIN_STOPS,
        "source": "NOAA MRMS multi-sensor precipitation (radar + gauges)",
    },
    "forecast-rain-3day": {
        "title": "Forecast rain, next 3 days",
        "units": "in",
        "stops": RAIN_STOPS,
        "source": "NWS National Digital Forecast Database (QPF)",
    },
    "peak-gust-7day": {
        "title": "Peak wind gusts, next 7 days",
        "units": "mph",
        "stops": GUST_STOPS,
        "source": "NWS National Digital Forecast Database (wind gust)",
    },
}


def overlay_dir(settings: Settings) -> Path:
    return Path(settings.data_dir) / "overlays"


def tiles_dir(settings: Settings) -> Path:
    return Path(settings.data_dir) / "tiles"


def publish_overlay(
    name: str,
    values: "np.ndarray",
    grid: "Grid",
    valid_from: datetime,
    valid_to: datetime,
    settings: Settings,
) -> dict:
    """`values` in display units (inches, mph); NaN or NODATA where unknown.

    `values` may be modified in place (NaN -> NODATA) to avoid copying a full grid.
    """
    import numpy as np

    from app.gis.raster import NODATA, render_tiles, write_cog

    spec = OVERLAYS[name]
    data = values.astype(np.float32, copy=False)
    data[~np.isfinite(data)] = NODATA
    meta = {
        "name": name,
        "title": spec["title"],
        "units": spec["units"],
        "source": spec["source"],
        "valid_from": valid_from.isoformat() + "Z",
        "valid_to": valid_to.isoformat() + "Z",
        "generated_at": utcnow().isoformat() + "Z",
        "legend": [{"value": s[0], "color": f"rgba({s[1]},{s[2]},{s[3]},{round(s[4] / 255, 2)})"} for s in spec["stops"][1:]],
        "tiles": f"/tiles/{name}/{{z}}/{{x}}/{{y}}.png",
        "download": f"/api/overlays/{name}.tif",
        "max_native_zoom": int(settings.tile_zooms.split("-")[-1]),
    }
    folder = overlay_dir(settings)
    cog = write_cog(folder / f"{name}.tif", data, grid, metadata={"title": spec["title"], "units": spec["units"],
                                                                "valid_from": meta["valid_from"], "valid_to": meta["valid_to"]})
    work = folder / f".work-{name}"
    try:
        meta.update(render_tiles(cog, tiles_dir(settings) / name, spec["stops"], settings.tile_zooms, work))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    (folder / f"{name}.json").write_text(json.dumps(meta, indent=2))
    return meta


def list_overlays(settings: Settings) -> list[dict]:
    folder = overlay_dir(settings)
    found = []
    for name in OVERLAYS:
        meta_path = folder / f"{name}.json"
        if meta_path.exists():
            found.append(json.loads(meta_path.read_text()))
    return found
