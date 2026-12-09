from datetime import datetime
from zoneinfo import ZoneInfo

from app.digest import build_digest, seconds_until


def test_digest_preview(client):
    client.post("/api/sites", json={"name": "Lakeshore Office Tower", "address": "233 S Wacker Dr, Chicago IL"})
    client.post("/api/sites", json={"name": "Brickell Event Lawn", "latitude": 25.76, "longitude": -80.19})
    digest = client.get("/api/digest").json()

    assert digest["subject"] == "Test Builders: 1 site at risk this week (Dec 7–13)"
    assert digest["sites_at_risk"] == 1 and digest["sites_total"] == 2
    text = digest["text"]
    assert "🔴 Lakeshore Office Tower" in text
    assert "Mon Dec 7 [WARNING]: Rainfall 1.50 in (limit > 1.00 in)" in text
    assert "Wed Dec 9 [WATCH]: Low temperature 21°F (limit < 25°F)" in text
    assert "✅ 1 site clear all week." in text
    assert "Brickell" not in text.split("✅")[0]
    assert "<strong>Lakeshore Office Tower</strong>" in digest["html"]


def test_digest_send_to_slack(client, fake):
    client.post("/api/sites", json={"name": "Lakeshore Office Tower", "latitude": 41.88, "longitude": -87.62})
    r = client.post("/api/digest/send")
    assert r.status_code == 200, r.text
    assert r.json()["sent_to"] == ["slack"]
    message = fake.slack_messages[0]["text"]
    assert message.startswith("*1 site at risk this week*")
    assert "<http://localhost:8000/|Open the risk map>" in message


def test_all_clear_digest():
    report = {
        "dates": ["2026-12-07", "2026-12-08"],
        "summary": {"sites_total": 3, "sites_at_risk": 0, "warning": 0, "watch": 0, "clear": 3, "unavailable": 0},
        "sites": [],
    }
    digest = build_digest(report)
    assert digest.subject == "All 3 sites clear this week (Dec 7–8)"


def test_html_is_escaped():
    report = {
        "dates": ["2026-12-07"],
        "summary": {"sites_total": 1, "sites_at_risk": 1, "warning": 1, "watch": 0, "clear": 0, "unavailable": 0},
        "sites": [
            {
                "name": "<script>x</script>",
                "address": None,
                "level": "warning",
                "days": [{"date": "2026-12-07", "level": "warning", "hits": [{"message": "Rain"}]}],
            }
        ],
    }
    assert "<script>" not in build_digest(report).html


def test_seconds_until():
    tz = ZoneInfo("America/Chicago")
    assert seconds_until("06:30", "America/Chicago", datetime(2026, 12, 8, 6, 0, tzinfo=tz)) == 30 * 60
    # Already past today's time: schedule for tomorrow.
    assert seconds_until("06:30", "America/Chicago", datetime(2026, 12, 8, 7, 0, tzinfo=tz)) == 23.5 * 3600


def test_site_context_line_lists_flood_zone_rain_and_alerts():
    site = {
        "name": "Buffalo Bayou Trail", "address": "Houston, TX", "level": "warning",
        "flood": {"zone": "AE", "sfha": True}, "footprint": None,
        "observed_rain": {"72h": {"max_in": 1.84}},
        "alerts": [{"event": "Flood Warning"}],
        "days": [{"date": "2026-12-07", "level": "warning", "hits": [{"message": "Rainfall 0.61 in"}]}],
    }
    report = {
        "dates": ["2026-12-07"],
        "summary": {"sites_total": 1, "sites_at_risk": 1, "warning": 1, "watch": 0, "clear": 0, "unavailable": 0},
        "sites": [site],
    }
    digest = build_digest(report)
    expected = 'In FEMA flood zone AE (100-year floodplain) · 1.84" of rain already fell in the past 72 h · NWS Flood Warning in effect'
    assert f"    {expected}\n" in digest.text
    assert f"_{expected}_" in digest.slack_text
    assert "100-year floodplain" in digest.html

    site.update(flood={"zone": "X", "sfha": False}, observed_rain=None, alerts=[])
    assert "flood zone" not in build_digest(report).text
