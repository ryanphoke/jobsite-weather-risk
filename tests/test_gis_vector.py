"""OGR features: FEMA flood zones (ESRI JSON), flood escalation in the report, and GIS exports."""

import io
import json
import zipfile

import pytest

pytest.importorskip("osgeo")

from osgeo import gdal, ogr  # noqa: E402

from app.gis import flood  # noqa: E402

CHICAGO = {"name": "Lakeshore Office Tower", "latitude": 41.8864, "longitude": -87.6186}


def esri_polygon(minx, miny, maxx, maxy):
    # ArcGIS outer rings run clockwise.
    return {"rings": [[[minx, miny], [minx, maxy], [maxx, maxy], [maxx, miny], [minx, miny]]]}


@pytest.fixture
def nfhl_fixture(tmp_path):
    fields = [
        {"name": "FLD_ZONE", "type": "esriFieldTypeString", "alias": "FLD_ZONE", "length": 17},
        {"name": "ZONE_SUBTY", "type": "esriFieldTypeString", "alias": "ZONE_SUBTY", "length": 76},
        {"name": "SFHA_TF", "type": "esriFieldTypeString", "alias": "SFHA_TF", "length": 1},
    ]
    payload = {
        "geometryType": "esriGeometryPolygon",
        "spatialReference": {"wkid": 4326},
        "fields": fields,
        "features": [
            {"attributes": {"FLD_ZONE": "X", "ZONE_SUBTY": "AREA OF MINIMAL FLOOD HAZARD", "SFHA_TF": "F"},
             "geometry": esri_polygon(-87.70, 41.85, -87.55, 41.95)},
            # A narrow AE strip running through the site.
            {"attributes": {"FLD_ZONE": "AE", "ZONE_SUBTY": None, "SFHA_TF": "T"},
             "geometry": esri_polygon(-87.6190, 41.87, -87.6182, 41.90)},
            # 300 m away: inside a 500 m rain buffer, but the site itself is not in it.
            {"attributes": {"FLD_ZONE": "V", "ZONE_SUBTY": None, "SFHA_TF": "T"},
             "geometry": esri_polygon(-87.6152, 41.87, -87.6140, 41.90)},
            # Far away: returned by the box query but not touching the site.
            {"attributes": {"FLD_ZONE": "VE", "ZONE_SUBTY": "COASTAL", "SFHA_TF": "T"},
             "geometry": esri_polygon(-87.605, 41.893, -87.603, 41.894)},
        ],
    }
    path = tmp_path / "nfhl.json"
    path.write_text(json.dumps(payload))
    return str(path)


def test_lookup_picks_most_hazardous_zone_touching_site(client, settings, nfhl_fixture):
    site_id = client.post("/api/sites", json=CHICAGO).json()["id"]
    with client.app.state.session_factory() as session:
        from app.models import Site

        site = session.get(Site, site_id)
        result = flood.lookup_flood_zone(site, settings, source=nfhl_fixture)
    # Not V or VE: those are nearby but don't touch the site itself.
    assert (result.zone, result.sfha) == ("AE", True)
    zones = {f["properties"]["zone"] for f in result.geojson["features"]}
    # Polygons within ~1 km are kept for the map; the VE one is ~1.1 km out.
    assert zones == {"X", "AE", "V"}


def test_outlined_site_counts_if_any_part_touches(client, settings, nfhl_fixture):
    from app.models import Site

    corridor = {"type": "LineString", "coordinates": [[-87.6170, 41.8864], [-87.6145, 41.8864]]}  # crosses the V strip
    site_id = client.post("/api/sites", json={"name": "Lakefront Path", "footprint": corridor}).json()["id"]
    with client.app.state.session_factory() as session:
        result = flood.lookup_flood_zone(session.get(Site, site_id), settings, source=nfhl_fixture)
    assert result.zone == "V"


def test_flood_zone_escalates_rain_watch_to_warning(client, settings, nfhl_fixture, monkeypatch):
    monkeypatch.setattr(flood, "nfhl_query_url", lambda *a, **k: nfhl_fixture)
    site_id = client.post("/api/sites", json=CHICAGO).json()["id"]
    r = client.post(f"/api/sites/{site_id}/flood-zone")
    assert r.status_code == 200, r.text
    assert r.json()["zone"] == "AE"

    # Day 1 has 1.5 in: turn "Heavy rain" off so the "Wet day" watch is what escalates.
    heavy = next(r for r in client.get("/api/rules").json() if r["name"] == "Heavy rain")
    client.patch(f"/api/rules/{heavy['id']}", json={"enabled": False})
    site = client.get("/api/risks").json()["sites"][0]
    assert site["flood"]["zone"] == "AE" and site["flood"]["sfha"] is True
    wet_day = next(h for h in site["days"][0]["hits"] if h["rule"] == "Wet day")
    assert wet_day["severity"] == "warning"
    assert wet_day["message"].endswith(", raised to a warning: flood zone AE")


def test_flood_step_in_pipeline(client, settings, nfhl_fixture, monkeypatch):
    from app.gis.pipeline import step_flood

    monkeypatch.setattr(flood, "nfhl_query_url", lambda *a, **k: nfhl_fixture)
    client.post("/api/sites", json=CHICAGO)
    with client.app.state.session_factory() as session:
        assert step_flood(session, client.app.state.http, settings) == {"checked": 1, "failed": 0}
        assert step_flood(session, client.app.state.http, settings) == {"checked": 0, "failed": 0}  # cached 30 days


@pytest.mark.parametrize("fmt, driver", [("geojson", "GeoJSON"), ("gpkg", "GPKG"), ("kml", "KML")])
def test_exports_open_in_ogr(client, fmt, driver):
    client.post("/api/sites", json=CHICAGO)
    pipeline = {"type": "LineString", "coordinates": [[-88.0, 41.7], [-87.62, 41.88]]}
    client.post("/api/sites", json={"name": "Gas Main", "footprint": pipeline})
    r = client.get(f"/api/export/sites.{fmt}")
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]

    path = f"/vsimem/test_export.{fmt}"
    gdal.FileFromMemBuffer(path, r.content)
    try:
        ds = ogr.Open(path)
        assert ds.GetDriver().GetName() == driver
        layer = ds.GetLayer(0)
        if fmt == "kml":
            # The KML reader exposes the Placemark name/description; other fields
            # are written as ExtendedData (what Google Earth shows in its popup).
            rows = {f.GetField("Name"): f for f in layer}
            assert rows["Lakeshore Office Tower"].GetField("Description").startswith("WARNING this week: ")
            assert b'<SimpleData name="risk_level">warning</SimpleData>' in r.content
        else:
            rows = {f.GetField("name"): f for f in layer}
            assert rows["Lakeshore Office Tower"].GetField("risk_level") == "warning"
            assert "Rainfall 1.50 in" in rows["Lakeshore Office Tower"].GetField("issues")
        assert set(rows) == {"Lakeshore Office Tower", "Gas Main"}
        assert rows["Gas Main"].GetGeometryRef().GetGeometryName() == "LINESTRING"
    finally:
        gdal.Unlink(path)


def test_shapefile_export_is_a_zip_of_points(client):
    client.post("/api/sites", json=CHICAGO)
    r = client.get("/api/export/sites.shp")
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert {n.rsplit(".", 1)[1] for n in names} >= {"shp", "shx", "dbf", "prj"}


def test_unknown_export_format(client):
    assert client.get("/api/export/sites.xlsx").status_code == 404
