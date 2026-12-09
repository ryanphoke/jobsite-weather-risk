"""MRMS observed rain: S3-style listing, incremental ingest, VRT accumulation, zonal stats, rules."""

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("osgeo")

import numpy as np  # noqa: E402

from app.gis.mrms import MRMSArchive  # noqa: E402
from app.gis.raster import NODATA  # noqa: E402
from tests.gis_helpers import hours_back, write_mrms_hours  # noqa: E402

PRODUCT = "MultiSensor_QPE_01H_Pass2_00.00"
NOW = datetime(2026, 12, 7, 14, 0)  # naive UTC
LATEST = NOW - timedelta(hours=2)  # Pass 2 latency


def one_mm_with_a_radar_gap(t, size):
    values = np.full((size, size), 1.0, dtype=np.float32)
    values[:, :10] = -3.0  # no radar coverage on the western edge, every hour
    if t.hour == 3:
        values[50:60, 50:60] = 25.0  # a 1-inch downpour in one spot
    return values


@pytest.fixture
def mrms_settings(settings, tmp_path):
    bucket = tmp_path / "noaa-mrms-pds" / "CONUS"
    write_mrms_hours(bucket, PRODUCT, hours_back(LATEST, 72), one_mm_with_a_radar_gap)
    return replace(settings, mrms_root=str(bucket), mrms_product=PRODUCT, tile_zooms="5-6")


def test_ingest_is_incremental(mrms_settings):
    archive = MRMSArchive(mrms_settings)
    first = archive.ingest(72, now=NOW)
    assert first == {"latest_hour": LATEST.isoformat() + "Z", "hours_available": 72, "hours_fetched": 72}

    # A new hour lands in the bucket: only that one is fetched.
    write_mrms_hours(Path(mrms_settings.mrms_root), PRODUCT, [LATEST + timedelta(hours=1)], one_mm_with_a_radar_gap)
    second = MRMSArchive(mrms_settings).ingest(72, now=NOW + timedelta(hours=1))
    assert second["hours_fetched"] == 1
    assert second["hours_available"] == 72


def test_accumulation_sums_hours_and_keeps_nodata(mrms_settings):
    archive = MRMSArchive(mrms_settings)
    archive.ingest(72, now=NOW)

    day = archive.accumulate(24)
    assert day.hours_used == 24 and day.complete
    assert day.end == LATEST and day.start == LATEST - timedelta(hours=24)
    assert day.array[100, 100] == pytest.approx(24.0)
    assert (day.array[:, :10] == NODATA).all()  # never covered by radar
    assert day.grid.geotransform[1] == pytest.approx(0.01)

    three_days = archive.accumulate(72)
    assert three_days.array[100, 100] == pytest.approx(72.0)
    # Three 03Z hours fall in the window, each with a 25 mm burst.
    assert three_days.array[55, 55] == pytest.approx(72 - 3 + 3 * 25)


def test_clip_to_bbox(mrms_settings):
    clipped = replace(mrms_settings, mrms_bbox="-88.0,41.5,-87.5,42.0", data_dir=mrms_settings.data_dir + "-clip")
    archive = MRMSArchive(clipped)
    archive.ingest(24, now=NOW)
    acc = archive.accumulate(24)
    assert acc.array.shape == (50, 50)


def test_pipeline_rain_reaches_rules_and_map(client, mrms_settings):
    from app.gis.pipeline import step_mrms

    client.app.state.settings = mrms_settings
    downpour_site = {"name": "Canal Street Lot", "latitude": 42.5 - 0.555, "longitude": -88.5 + 0.555}  # cell (55, 55)
    client.post("/api/sites", json=downpour_site)

    with client.app.state.session_factory() as session:
        result = step_mrms(session, client.app.state.http, mrms_settings, now=NOW)
    assert result["windows"]["72h"]["hours_used"] == 72

    site = client.get("/api/risks").json()["sites"][0]
    rain = site["observed_rain"]
    assert rain["72h"]["max_in"] == pytest.approx(144 / 25.4, abs=0.01)  # worst cell in the 500 m buffer
    assert rain["72h"]["mean_in"] <= rain["72h"]["max_in"]
    assert rain["72h"]["cells"] >= 1
    today = site["days"][0]
    assert today["forecast"]["observed_rain_72h_in"] == pytest.approx(144 / 25.4, abs=0.01)
    assert "Saturated ground" in [h["rule"] for h in today["hits"]]
    assert all("Saturated ground" not in [h["rule"] for h in d["hits"]] for d in site["days"][1:])

    overlays = {o["name"]: o for o in client.get("/api/overlays").json()}
    assert overlays["observed-rain-72h"]["valid_to"] == LATEST.isoformat() + "Z"
    assert any((Path(mrms_settings.data_dir) / "tiles" / "observed-rain-72h").rglob("*.png"))
