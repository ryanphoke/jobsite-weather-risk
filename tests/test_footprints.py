"""Site footprints (outlines for large and linear jobs) and plain-Python geometry fallbacks."""

from app.gis.geo import point_in_geometry

SUBDIVISION = {
    "type": "Polygon",
    "coordinates": [[[-87.70, 41.85], [-87.60, 41.85], [-87.60, 41.92], [-87.70, 41.92], [-87.70, 41.85]]],
}
PIPELINE = {"type": "LineString", "coordinates": [[-88.0, 41.7], [-87.8, 41.8], [-87.62, 41.88]]}


def test_site_from_footprint_only_gets_a_pin_on_the_outline(client):
    r = client.post("/api/sites", json={"name": "Lakeview Subdivision", "footprint": SUBDIVISION})
    assert r.status_code == 201, r.text
    site = r.json()
    assert site["footprint"]["type"] == "Polygon"
    assert point_in_geometry(site["longitude"], site["latitude"], SUBDIVISION)


def test_linear_site_and_report_includes_footprint(client):
    r = client.post("/api/sites", json={"name": "Gas Main Replacement", "footprint": PIPELINE})
    assert r.status_code == 201, r.text
    report = client.get("/api/risks").json()
    assert report["sites"][0]["footprint"]["type"] == "LineString"


def test_bad_footprints_are_rejected(client):
    point = {"type": "Point", "coordinates": [-87.6, 41.9]}
    open_ring = {"type": "Polygon", "coordinates": [[[-87.7, 41.8], [-87.6, 41.8], [-87.6, 41.9]]]}
    swapped = {"type": "LineString", "coordinates": [[41.8, -187.6], [41.9, -87.6]]}
    for footprint in (point, open_ring, swapped):
        r = client.post("/api/sites", json={"name": "Bad", "footprint": footprint})
        assert r.status_code == 422, footprint


def test_moving_a_site_clears_location_based_results(client):
    site = client.post("/api/sites", json={"name": "Yard", "latitude": 41.88, "longitude": -87.62}).json()
    r = client.patch(f"/api/sites/{site['id']}", json={"footprint": SUBDIVISION})
    assert r.json()["footprint"]["type"] == "Polygon"
    r = client.patch(f"/api/sites/{site['id']}", json={"footprint": None})
    assert r.json()["footprint"] is None


def test_point_in_polygon_handles_holes_and_multipolygons():
    donut = {
        "type": "Polygon",
        "coordinates": [
            [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
            [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]],
        ],
    }
    assert point_in_geometry(1, 1, donut)
    assert not point_in_geometry(5, 5, donut)
    multi = {"type": "MultiPolygon", "coordinates": [donut["coordinates"], [[[20, 20], [21, 20], [21, 21], [20, 20]]]]}
    assert point_in_geometry(20.8, 20.2, multi)
    assert not point_in_geometry(15, 15, multi)
