CHICAGO = {"name": "Lakeshore Office Tower", "latitude": 41.8864, "longitude": -87.6186}
MIAMI = {"name": "Brickell Event Lawn", "latitude": 25.7617, "longitude": -80.1918}


def add(client, body):
    response = client.post("/api/sites", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_health_and_map_page(client):
    assert client.get("/health").json()["status"] == "ok"
    page = client.get("/")
    assert page.status_code == 200
    assert "leaflet" in page.text.lower()


def test_default_rules_seeded(client):
    names = [r["name"] for r in client.get("/api/rules").json()]
    assert "Heavy rain" in names and "High winds" in names and "Dangerous heat" in names


def test_create_site_with_address_geocodes(client, fake):
    site = add(client, {"name": "Willis Tower Retrofit", "address": "233 S Wacker Dr, Chicago IL"})
    assert site["address"] == "233 S WACKER DR, CHICAGO, IL, 60606"
    assert site["latitude"] == 41.8789 and site["longitude"] == -87.6359
    assert fake.calls["census"] == 1


def test_create_site_bad_address_and_validation(client):
    r = client.post("/api/sites", json={"name": "Lost", "address": "Nowhere Lane"})
    assert r.status_code == 422
    assert "No match" in r.json()["detail"]
    assert client.post("/api/sites", json={"name": "No location"}).status_code == 422
    assert client.post("/api/sites", json={"name": "Half", "latitude": 40}).status_code == 422
    assert client.post("/api/sites", json={"name": "Bad", "latitude": 99, "longitude": 0}).status_code == 422


def test_site_crud(client):
    site = add(client, CHICAGO)
    r = client.patch(f"/api/sites/{site['id']}", json={"notes": "Crane up Tuesday", "active": False})
    assert r.json()["notes"] == "Crane up Tuesday"
    assert client.get("/api/sites").json() == []
    assert len(client.get("/api/sites", params={"include_inactive": True}).json()) == 1
    assert client.delete(f"/api/sites/{site['id']}").status_code == 204
    assert client.get(f"/api/sites/{site['id']}").status_code == 404


def test_risk_report_by_day(client):
    chicago = add(client, CHICAGO)
    miami = add(client, MIAMI)
    report = client.get("/api/risks").json()

    assert report["summary"] == {
        "sites_total": 2, "sites_at_risk": 1, "warning": 1, "watch": 0, "clear": 1, "unavailable": 0, "alerts": 0,
    }
    sites = {s["id"]: s for s in report["sites"]}
    assert sites[miami["id"]]["level"] == "none"
    chi = sites[chicago["id"]]
    assert chi["level"] == "warning"
    assert [d["level"] for d in chi["days"][:4]] == ["warning", "warning", "watch", "none"]

    day1, day2, day3 = report["by_day"][:3]
    assert day1["date"] == "2026-12-07"
    assert day1["sites"][0]["name"] == "Lakeshore Office Tower"
    assert [h["rule"] for h in day1["sites"][0]["hits"]] == ["Heavy rain"]
    assert day1["sites"][0]["hits"][0]["also_matched"] == ["Wet day"]
    assert [h["rule"] for h in day2["sites"][0]["hits"]] == ["High winds", "Strong gusts"]
    assert [h["rule"] for h in day3["sites"][0]["hits"]] == ["Hard freeze"]
    assert report["by_day"][3]["sites"] == []


def test_forecast_cached_per_grid_point(client, fake):
    add(client, CHICAGO)
    add(client, {**CHICAGO, "name": "Next door", "latitude": 41.8870})  # same grid cell
    client.get("/api/risks")
    assert fake.calls == {"points": 2, "gridpoints": 1, "alerts": 1}  # two sites, one grid download

    client.get("/api/risks")
    client.get("/api/sites/1/forecast")
    # Forecast and alerts both served from cache (alerts refresh every 10 minutes).
    assert fake.calls == {"points": 2, "gridpoints": 1, "alerts": 1}
    assert fake.user_agents == {"JobSiteRiskTests/1.0 (tests@example.com)"}


def test_stale_cache_used_when_nws_is_down(client, fake, settings):
    from app.db import make_engine
    from app.models import ForecastCache

    add(client, CHICAGO)
    client.get("/api/risks")

    # Age the cache past its TTL, then make NWS fail.
    _, factory = make_engine(settings.database_url)
    with factory() as s:
        for row in s.query(ForecastCache):
            row.fetched_at = row.fetched_at.replace(year=2020)
        s.commit()
    fake.fail_gridpoints = True

    site = client.get("/api/risks").json()["sites"][0]
    assert site["stale"] is True
    assert site["level"] == "warning"
    assert fake.calls["gridpoints"] == 1 + 3  # original + 3 failed attempts


def test_site_outside_coverage_is_unavailable_not_an_error(client):
    add(client, CHICAGO)
    add(client, {"name": "London Office", "latitude": 51.5, "longitude": 0.12})
    report = client.get("/api/risks").json()
    london = next(s for s in report["sites"] if s["name"] == "London Office")
    assert london["level"] == "unavailable"
    assert "outside" in london["error"]
    assert report["summary"]["unavailable"] == 1


def test_rules_are_configurable(client):
    add(client, MIAMI)  # a calm week: 22 C highs (~72 F)
    assert client.get("/api/risks").json()["summary"]["sites_at_risk"] == 0

    r = client.post(
        "/api/rules",
        json={"name": "Warm for pours", "metric": "temp_max_f", "operator": ">", "threshold": 70, "severity": "watch"},
    )
    assert r.status_code == 201
    rule_id = r.json()["id"]
    report = client.get("/api/risks").json()
    assert report["summary"]["watch"] == 1
    assert report["by_day"][0]["sites"][0]["hits"][0]["message"] == "High temperature 72°F (limit > 70°F)"

    client.patch(f"/api/rules/{rule_id}", json={"enabled": False})
    assert client.get("/api/risks").json()["summary"]["sites_at_risk"] == 0

    bad = client.post("/api/rules", json={"name": "x", "metric": "snow_ft", "operator": ">", "threshold": 1})
    assert bad.status_code == 422
    assert client.delete(f"/api/rules/{rule_id}").status_code == 204


def test_days_parameter_limits(client):
    add(client, CHICAGO)
    assert len(client.get("/api/risks", params={"days": 3}).json()["dates"]) == 3
    assert client.get("/api/risks", params={"days": 10}).status_code == 422


def test_read_only_mode_blocks_writes_but_not_reads(client, settings):
    from dataclasses import replace

    client.post("/api/sites", json={"name": "Lakeshore Office Tower", "latitude": 41.88, "longitude": -87.62})
    client.app.state.settings = replace(settings, read_only=True)

    assert client.get("/health").json()["read_only"] is True
    assert client.get("/api/risks").status_code == 200
    assert client.get("/api/sites").status_code == 200
    assert client.get("/api/digest").status_code == 200
    assert client.post("/api/geocode", json={"address": "233 S Wacker Dr, Chicago IL"}).status_code == 200

    blocked = [
        client.post("/api/sites", json={"name": "X", "latitude": 41.0, "longitude": -87.0}),
        client.patch("/api/sites/1", json={"name": "Renamed"}),
        client.delete("/api/sites/1"),
        client.post("/api/rules", json={"name": "Hot", "metric": "temp_max_f", "operator": ">", "threshold": 90}),
        client.post("/api/digest/send"),
        client.post("/api/gis/refresh"),
    ]
    assert [r.status_code for r in blocked] == [403] * len(blocked)
    assert "read-only demo" in blocked[0].json()["detail"]
    assert client.get("/api/sites/1").json()["name"] == "Lakeshore Office Tower"
