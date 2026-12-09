"""NWS alerts: zone (UGC) matching, polygon matching, day windows, and the map GeoJSON."""

from datetime import datetime, timedelta, timezone

from tests.conftest import NOW

CHICAGO = {"name": "Lakeshore Office Tower", "latitude": 41.8864, "longitude": -87.6186}  # zone ZZZ838
MIAMI = {"name": "Brickell Event Lawn", "latitude": 25.7617, "longitude": -80.1918}  # zone ZZZ515

# Alert expiry is checked against the real clock, so keep "ends" in the real future.
FUTURE = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
MIAMI_BOX = [[[-80.4, 25.6], [-80.0, 25.6], [-80.0, 25.9], [-80.4, 25.9], [-80.4, 25.6]]]


def alert(id, event, severity, ugc=(), geometry=None, onset=None, ends=FUTURE):
    return {
        "type": "Feature",
        "geometry": geometry,
        "properties": {
            "id": id,
            "event": event,
            "severity": severity,
            "headline": f"{event} issued for testing",
            "onset": onset or (NOW + timedelta(days=1)).isoformat(),  # from Dec 8, 08:00 Chicago
            "ends": ends,
            "geocode": {"UGC": list(ugc)},
        },
    }


def test_zone_based_alert_matches_site_by_ugc(client, fake):
    fake.alerts = [alert("a1", "Winter Storm Warning", "Severe", ugc=["ZZZ838", "ZZZ001"])]
    client.post("/api/sites", json=CHICAGO)
    report = client.get("/api/risks").json()
    site = report["sites"][0]

    assert [a["event"] for a in site["alerts"]] == ["Winter Storm Warning"]
    day1, day2 = site["days"][:2]
    assert not any(h["metric"] == "nws_alert" for h in day1["hits"])  # starts on day 2
    nws = [h for h in day2["hits"] if h["metric"] == "nws_alert"]
    assert nws[0]["rule"] == "NWS Winter Storm Warning"
    assert nws[0]["severity"] == "warning"
    assert nws[0]["message"].startswith("NWS Winter Storm Warning until ")
    assert report["summary"]["alerts"] == 1


def test_polygon_alert_matches_by_geometry(client, fake):
    fake.alerts = [alert("p1", "Flood Advisory", "Moderate", geometry={"type": "Polygon", "coordinates": MIAMI_BOX})]
    client.post("/api/sites", json=MIAMI)
    client.post("/api/sites", json=CHICAGO)
    sites = {s["name"]: s for s in client.get("/api/risks").json()["sites"]}

    assert [a["event"] for a in sites["Brickell Event Lawn"]["alerts"]] == ["Flood Advisory"]
    assert sites["Lakeshore Office Tower"]["alerts"] == []
    # Miami's forecast is calm, so the alert alone makes it a "watch".
    assert sites["Brickell Event Lawn"]["level"] == "watch"


def test_polygon_alert_is_not_matched_by_its_county_code(client, fake):
    # A river Flood Warning: polygon around a river 20 km away, UGC names the site's county.
    river = [[[-87.9, 41.6], [-87.85, 41.6], [-87.85, 41.65], [-87.9, 41.65], [-87.9, 41.6]]]
    fake.alerts = [alert("r1", "Flood Warning", "Severe", ugc=["ZZC838"], geometry={"type": "Polygon", "coordinates": river})]
    client.post("/api/sites", json=CHICAGO)
    assert client.get("/api/risks").json()["sites"][0]["alerts"] == []


def test_expired_and_ignored_alerts_are_dropped(client, fake):
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    fake.alerts = [
        alert("old", "Wind Advisory", "Moderate", ugc=["ZZZ838"], ends=past),
        alert("aq", "Air Quality Alert", "Moderate", ugc=["ZZZ838"]),
    ]
    client.post("/api/sites", json=CHICAGO)
    assert client.get("/api/risks").json()["sites"][0]["alerts"] == []


def test_alerts_geojson_draws_zone_alerts_from_zone_outlines(client, fake):
    fake.alerts = [
        alert("z1", "Wind Advisory", "Minor", ugc=["ZZZ838"]),
        alert("p1", "Flood Advisory", "Moderate", geometry={"type": "Polygon", "coordinates": MIAMI_BOX}),
    ]
    client.post("/api/sites", json=CHICAGO)
    client.post("/api/sites", json=MIAMI)
    collection = client.get("/api/alerts").json()

    features = {f["properties"]["id"]: f for f in collection["features"]}
    assert features["z1"]["properties"]["geometry_source"] == "zones"
    assert features["z1"]["geometry"]["type"] in {"Polygon", "MultiPolygon", "GeometryCollection"}
    assert features["z1"]["properties"]["sites"] == ["Lakeshore Office Tower"]
    assert features["p1"]["properties"]["geometry_source"] == "polygon"
    assert features["p1"]["properties"]["level"] == "watch"
    zones_fetched = fake.calls["zones"]
    client.get("/api/alerts")
    assert fake.calls["zones"] == zones_fetched  # zone outlines are cached


def test_alerts_feed_failure_does_not_break_report(client, fake):
    fake.fail_alerts = True
    client.post("/api/sites", json=CHICAGO)
    report = client.get("/api/risks").json()
    assert report["sites"][0]["level"] == "warning"  # forecast rules still evaluated
    assert report["sites"][0]["alerts"] == []
