from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.windows import WindowCriteria, find_windows, hourly

from .conftest import NOW

CHI = ZoneInfo("America/Chicago")
TUE = datetime(2026, 12, 8, tzinfo=CHI)  # local midnight; NOW is Mon Dec 7, 8 a.m. Chicago


def at(day: datetime, hour: int) -> datetime:
    return day.replace(hour=hour).astimezone(timezone.utc)


def entry(start: datetime, hours: int, value: float) -> dict:
    return {"validTime": f"{start.isoformat()}/PT{hours}H", "value": value}


def calm_week(**overrides) -> dict:
    """Dry, light wind, 10 °C all week from Monday midnight, plus any extra entries per layer."""
    start = at(datetime(2026, 12, 7, tzinfo=CHI), 0)
    base = {
        "quantitativePrecipitation": {"uom": "wmoUnit:mm", "values": [entry(start, 168, 0)]},
        "probabilityOfPrecipitation": {"uom": "wmoUnit:percent", "values": [entry(start, 168, 5)]},
        "windSpeed": {"uom": "wmoUnit:km_h-1", "values": [entry(start, 168, 10)]},
        "windGust": {"uom": "wmoUnit:km_h-1", "values": [entry(start, 168, 20)]},
        "temperature": {"uom": "wmoUnit:degC", "values": [entry(start, 168, 10)]},
    }
    for layer, values in overrides.items():
        uom = base.get(layer, {}).get("uom", "wmoUnit:degC")
        base[layer] = {"uom": uom, "values": values}
    return base


def tuesday(days: list[dict]) -> dict:
    return next(d for d in days if d["date"] == "2026-12-08")


def test_clear_day_is_one_long_window():
    day = tuesday(find_windows(calm_week(), "America/Chicago", WindowCriteria(), now=NOW))
    assert [(w["start"], w["end"], w["hours"]) for w in day["windows"]] == [
        ("2026-12-08T07:00:00-06:00", "2026-12-08T18:00:00-06:00", 11)
    ]
    assert day["windows"][0]["max_gust_mph"] == 12  # 20 km/h


def test_afternoon_rain_leaves_a_morning_window_for_short_jobs_only():
    start = at(datetime(2026, 12, 7, tzinfo=CHI), 0)
    layers = calm_week(
        quantitativePrecipitation=[entry(start, 36, 0), entry(at(TUE, 12), 6, 6.0), entry(at(TUE, 18), 120, 0)],
        probabilityOfPrecipitation=[entry(start, 36, 5), entry(at(TUE, 12), 6, 80), entry(at(TUE, 18), 120, 5)],
    )
    four = tuesday(find_windows(layers, "America/Chicago", WindowCriteria(hours=4), now=NOW))
    assert [(w["start"][11:16], w["end"][11:16]) for w in four["windows"]] == [("07:00", "12:00")]

    six = tuesday(find_windows(layers, "America/Chicago", WindowCriteria(hours=6), now=NOW))
    assert six["windows"] == []
    assert six["blocked_by"] == ["rain in the forecast", "rain chance too high"]


def test_cold_morning_delays_a_pour():
    start = at(datetime(2026, 12, 7, tzinfo=CHI), 0)
    layers = calm_week(temperature=[entry(start, 34, 2.0), entry(at(TUE, 10), 134, 8.0)])  # 35.6 °F until 10 a.m.
    criteria = WindowCriteria(hours=6, min_temp_f=40)
    day = tuesday(find_windows(layers, "America/Chicago", criteria, now=NOW))
    assert [(w["start"][11:16], w["end"][11:16], w["temp_low_f"]) for w in day["windows"]] == [("10:00", "18:00", 46)]


def test_outline_uses_its_coldest_cell():
    start = at(datetime(2026, 12, 7, tzinfo=CHI), 0)
    layers = calm_week(temperatureLow=[entry(start, 168, 1.0)])  # warm cell 10 °C, cold cell 1 °C
    day = tuesday(find_windows(layers, "America/Chicago", WindowCriteria(min_temp_f=40), now=NOW))
    assert day["windows"] == [] and day["blocked_by"] == ["too cold"]


def test_gusts_and_missing_rain_data_block_hours():
    start = at(datetime(2026, 12, 7, tzinfo=CHI), 0)
    gusty = calm_week(windGust=[entry(start, 168, 60)])  # 37 mph
    assert tuesday(find_windows(gusty, "America/Chicago", WindowCriteria(), now=NOW))["blocked_by"] == ["gusts too strong"]
    assert tuesday(find_windows(gusty, "America/Chicago", WindowCriteria(max_gust_mph=40), now=NOW))["windows"]

    no_rain_data = {k: v for k, v in calm_week().items() if k not in ("quantitativePrecipitation", "probabilityOfPrecipitation")}
    day = tuesday(find_windows(no_rain_data, "America/Chicago", WindowCriteria(), now=NOW))
    assert day["blocked_by"] == ["no forecast for those hours"]


def test_hours_already_past_are_skipped():
    two_pm = datetime(2026, 12, 7, 14, tzinfo=CHI).astimezone(timezone.utc)
    days = find_windows(calm_week(), "America/Chicago", WindowCriteria(hours=6), now=two_pm)
    assert days[0]["date"] == "2026-12-07"
    assert days[0]["windows"] == [] and days[0]["blocked_by"] == ["not enough working hours left"]
    after_work = datetime(2026, 12, 7, 19, tzinfo=CHI).astimezone(timezone.utc)
    assert find_windows(calm_week(), "America/Chicago", WindowCriteria(), now=after_work)[0]["date"] == "2026-12-08"


def test_hourly_spreads_rain_and_keeps_worst_value():
    t0 = at(TUE, 6)
    layers = {
        "quantitativePrecipitation": {"uom": "wmoUnit:mm", "values": [entry(t0, 6, 25.4)]},
        "windGust": {"uom": "wmoUnit:km_h-1", "values": [entry(t0, 2, 10), entry(t0, 1, 30)]},
    }
    hours = hourly(layers, t0, t0 + timedelta(hours=6))
    assert len(hours) == 6
    assert hours[t0]["rain_in"] == pytest.approx(1 / 6)
    assert hours[t0]["gust_mph"] == pytest.approx(30 * 0.621371)


def test_work_windows_endpoint(client, monkeypatch):
    import app.main as main

    real = main.find_windows
    monkeypatch.setattr(main, "find_windows", lambda layers, tz, criteria, days=7, now=None: real(layers, tz, criteria, days, NOW))
    site = client.post("/api/sites", json={"name": "Lakeshore Office Tower", "latitude": 41.88, "longitude": -87.62}).json()

    body = client.get(f"/api/sites/{site['id']}/work-windows", params={"hours": 6}).json()
    assert body["criteria"]["hours"] == 6 and body["time_zone"] == "America/Chicago"
    by_date = {d["date"]: d for d in body["days"]}
    # Fixture: Monday is wet (1.5 in, 90%), Tuesday gusts 45 mph, the rest calm.
    assert by_date["2026-12-07"]["blocked_by"][0] in ("rain in the forecast", "rain chance too high")
    assert by_date["2026-12-08"]["blocked_by"] == ["gusts too strong"]
    assert by_date["2026-12-10"]["windows"][0]["hours"] == 11

    assert client.get(f"/api/sites/{site['id']}/work-windows", params={"hours": 12}).status_code == 422
    assert client.get("/api/sites/999/work-windows").status_code == 404


def test_tagged_rules_only_check_tagged_sites(client):
    concrete = client.post(
        "/api/sites", json={"name": "Parking Deck", "latitude": 41.88, "longitude": -87.62, "tags": ["Concrete ", "concrete"]}
    ).json()
    assert concrete["tags"] == ["concrete"]
    client.post("/api/sites", json={"name": "Event Lawn", "latitude": 41.89, "longitude": -87.61, "tags": ["events"]})

    rule = client.post("/api/rules", json={
        "name": "Too cold to pour", "metric": "temp_min_f", "operator": "<", "threshold": 40,
        "severity": "warning", "tags": ["concrete"],
    }).json()
    assert rule["tags"] == ["concrete"]

    def hits(name):
        site = next(s for s in client.get("/api/risks").json()["sites"] if s["name"] == name)
        return {h["rule"] for d in site["days"] for h in d["hits"]}

    assert "Too cold to pour" in hits("Parking Deck")
    assert "Too cold to pour" not in hits("Event Lawn")

    client.patch(f"/api/rules/{rule['id']}", json={"tags": None})  # now every site
    assert "Too cold to pour" in hits("Event Lawn")

    client.patch(f"/api/sites/{concrete['id']}", json={"tags": []})
    assert client.get(f"/api/sites/{concrete['id']}").json()["tags"] == []
    assert client.post("/api/sites", json={"name": "X", "latitude": 41, "longitude": -87, "tags": ["no!"]}).status_code == 422


def test_demo_seed_tags_and_rules_are_idempotent(settings):
    from app.db import init_db, make_engine
    from app.models import RiskRule, Site
    from app.seed import DEMO_RULES, seed_demo_extras, seed_demo_sites

    engine, factory = make_engine(settings.database_url)
    init_db(engine)
    with factory() as session:
        assert seed_demo_sites(session) == 15
        assert seed_demo_extras(session) == (15, len(DEMO_RULES))
        assert seed_demo_extras(session) == (0, 0)
        deck = session.query(Site).filter_by(name="Wasatch Front Warehouse").one()
        assert deck.tags == ["concrete"]
        assert session.query(RiskRule).filter_by(name="Too cold to pour").one().tags == ["concrete"]
