"""NDFD GRIB2-style rasters: syncing, band timing, units, sampling, footprints, and the report."""

from datetime import timedelta
from pathlib import Path

import pytest

pytest.importorskip("osgeo")

from dataclasses import replace  # noqa: E402

from app.forecast import summarize  # noqa: E402
from app.gis.ndfd import ELEMENTS, NDFDArchive, NDFDError  # noqa: E402
from tests.conftest import CHICAGO_MIDNIGHT, NOW  # noqa: E402
from tests.gis_helpers import NDFDWindow, write_ndfd  # noqa: E402

START = CHICAGO_MIDNIGHT.replace(tzinfo=None)  # Dec 7 00:00 Chicago = 06:00 UTC
ISSUED = START - timedelta(hours=1)
CHICAGO = (-87.6186, 41.8864)
PIPE_COLD_END = (-87.70, 41.95)  # a cell ~10 km away that is colder


class FakeSite:
    def __init__(self, id, lat, lon, footprint=None):
        self.id, self.latitude, self.longitude, self.footprint = id, lat, lon, footprint


def build_ndfd(root, window: NDFDWindow, temp_unit="[C]"):
    """Day 1: 1.57 in rain. Day 2 (hours 30-32): gusts 20 m/s (~45 mph). A cold cell at PIPE_COLD_END."""
    cold_col, cold_row = window.local(*PIPE_COLD_END)

    def temp(value):
        grid = window.full(value)
        grid[cold_row, cold_col] = -10.0
        return grid

    hourly = [START + timedelta(hours=h) for h in range(1, 73)]  # VP.001-003: hourly
    six_hourly = [START + timedelta(hours=h) for h in range(78, 169, 6)]  # VP.004-007: 6-hourly
    write_ndfd(root, "VP.001-003", "temp", temp_unit, window, [(t, temp(5.0)) for t in hourly], ISSUED)
    write_ndfd(root, "VP.004-007", "temp", "[C]", window, [(t, temp(5.0)) for t in six_hourly], ISSUED)
    write_ndfd(root, "VP.001-003", "apt", "[C]", window, [(t, window.full(3.0)) for t in hourly], ISSUED)
    write_ndfd(root, "VP.001-003", "wspd", "[m/s]", window, [(t, window.full(5.0)) for t in hourly], ISSUED)
    gusts = [(t, window.full(20.0 if 30 <= (t - START).total_seconds() / 3600 <= 32 else 8.0)) for t in hourly]
    write_ndfd(root, "VP.001-003", "wgust", "[m/s]", window, gusts, ISSUED)
    write_ndfd(root, "VP.001-003", "qpf", "[kg/(m^2)]", window,
               [(START + timedelta(hours=6 * k), window.full(10.0)) for k in range(1, 5)], ISSUED)
    write_ndfd(root, "VP.001-003", "pop12", "[%]", window,
               [(START + timedelta(hours=12), window.full(90.0)), (START + timedelta(hours=24), window.full(80.0))], ISSUED)


@pytest.fixture
def ndfd_settings(settings, tmp_path):
    window = NDFDWindow(-87.75, 41.85, size=30)
    build_ndfd(tmp_path / "noaa-ndfd", window)
    return replace(settings, ndfd_root=str(tmp_path / "noaa-ndfd"), tile_zooms="4-5"), window


def test_sync_mirrors_and_skips_unchanged(ndfd_settings):
    settings, _ = ndfd_settings
    archive = NDFDArchive(settings)
    first = archive.sync()
    assert first == {"files": 7, "downloaded": 7}  # no qpf/pop12/wspd/wgust/apt for days 4-7 in this fixture
    assert NDFDArchive(settings).sync()["downloaded"] == 0


def test_band_timing(ndfd_settings):
    settings, _ = ndfd_settings
    archive = NDFDArchive(settings)
    archive.sync()
    by_file = {e.file: e for e in ELEMENTS}

    temp = archive.band_refs(by_file["temp"])
    assert temp[0].start == START + timedelta(hours=1) and temp[0].hours == 1
    assert temp[71].start == START + timedelta(hours=72) and temp[71].hours == 6  # bridges to the 6-hourly part
    assert temp[-1].hours == 6

    qpf = archive.band_refs(by_file["qpf"])
    # Accumulations are stamped with their END time.
    assert [(r.start - START).total_seconds() / 3600 for r in qpf] == [0, 6, 12, 18]
    assert all(r.hours == 6 for r in qpf)


def test_unit_mismatch_is_caught(settings, tmp_path):
    window = NDFDWindow(-87.75, 41.85, size=10)
    build_ndfd(tmp_path / "ndfd-kelvin", window, temp_unit="[K]")
    archive = NDFDArchive(replace(settings, ndfd_root=str(tmp_path / "ndfd-kelvin")))
    archive.sync()
    with pytest.raises(NDFDError, match="expected \\[C\\]"):
        archive.sample([FakeSite(1, CHICAGO[1], CHICAGO[0])])


def test_sample_point_site_matches_the_forecast(ndfd_settings):
    settings, _ = ndfd_settings
    archive = NDFDArchive(settings)
    sample = archive.sample([FakeSite(1, CHICAGO[1], CHICAGO[0]), FakeSite(2, 25.76, -80.19)])

    assert sample.outside == [2]
    assert sample.site_cells == {1: 1}
    days = summarize(sample.site_layers[1], "America/Chicago", 7, NOW)
    day1, day2 = days[0], days[1]
    assert day1.precip_in == pytest.approx(40 / 25.4, abs=0.01)
    assert day1.precip_chance_pct == 90
    assert day2.gust_mph == pytest.approx(20 * 2.236936, abs=0.1)
    assert day1.temp_max_f == pytest.approx(41.0)  # 5 °C
    assert len(days) == 7  # the 6-hourly days 4-7 file fills out the week

    assert sample.gust_max_ms.max() == pytest.approx(20.0)
    assert sample.qpf_total_mm.max() == pytest.approx(40.0)


def test_footprint_takes_the_worst_cell(ndfd_settings):
    settings, _ = ndfd_settings
    pipeline = {"type": "LineString", "coordinates": [list(CHICAGO), list(PIPE_COLD_END)]}
    sample = NDFDArchive(settings).sample([FakeSite(1, CHICAGO[1], CHICAGO[0], footprint=pipeline)])
    assert sample.site_cells[1] > 3
    layers = sample.site_layers[1]
    assert "temperatureLow" in layers
    day1 = summarize(layers, "America/Chicago", 7, NOW)[0]
    assert day1.temp_min_f == pytest.approx(14.0)  # -10 °C at the cold end of the line
    assert day1.temp_max_f == pytest.approx(41.0)


def test_pipeline_step_feeds_the_report(client, fake, ndfd_settings, monkeypatch):
    from app.gis.pipeline import step_ndfd

    settings, _ = ndfd_settings
    settings = replace(settings, forecast_source="ndfd")
    client.app.state.settings = settings
    client.post("/api/sites", json={"name": "Lakeshore Office Tower", "latitude": CHICAGO[1], "longitude": CHICAGO[0]})

    with client.app.state.session_factory() as session:
        result = step_ndfd(session, client.app.state.http, settings)
    assert result["sites_sampled"] == 1
    assert set(result["overlays"]) == {"peak-gust-7day", "forecast-rain-3day"}

    report = client.get("/api/risks").json()
    site = report["sites"][0]
    # NDFD drives the report; the API is asked once per grid cell, only to carry rain past day 3.
    assert site["forecast_source"] == "ndfd+api"
    assert fake.calls["gridpoints"] == 1
    day1, day2 = site["days"][:2]
    assert day1["hits"][0]["rule"] == "Heavy rain" and day1["hits"][0]["also_matched"] == ["Wet day"]
    assert "Strong gusts" in [h["rule"] for h in day2["hits"]]

    overlays = {o["name"]: o for o in client.get("/api/overlays").json()}
    assert overlays["peak-gust-7day"]["units"] == "mph"
    assert client.get("/api/overlays/peak-gust-7day.tif").status_code == 200
    tile_paths = list((Path(settings.data_dir) / "tiles" / "peak-gust-7day").rglob("*.png"))
    assert tile_paths
    rel = tile_paths[0].relative_to(Path(settings.data_dir))
    assert client.get("/" + rel.as_posix()).status_code == 200
