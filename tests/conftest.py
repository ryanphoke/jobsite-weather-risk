"""Shared fixtures: a temp database and a fake NWS / Census / Slack via httpx.MockTransport."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

# A fixed "now": Monday Dec 7, 2026, 14:00 UTC (8:00 a.m. in Chicago).
NOW = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)


def iso(dt: datetime, duration: str) -> str:
    return f"{dt.isoformat()}/{duration}"


def make_gridpoint(start: datetime, *, rainy: bool = True) -> dict:
    """A small but realistic gridpoint payload, starting at local midnight in Chicago (06:00 UTC).

    Day 1 (start date): 1.5 in of rain (warning) and gusts 50 km/h (31 mph, below the 40 mph watch rule).
    Day 2: wind 56 km/h sustained (~35 mph -> warning), gusts 72 km/h (~45 mph -> watch).
    Day 3: hard freeze, low -6 C (21 F -> watch).
    Days 4-7: quiet.
    """
    day = timedelta(days=1)
    rain_mm = 38.1 if rainy else 0.0  # 1.5 in
    temps = []
    for i in range(7):
        low = -6.0 if i == 2 else 2.0
        temps.append({"validTime": iso(start + i * day, "PT12H"), "value": low})
        temps.append({"validTime": iso(start + i * day + timedelta(hours=12), "PT12H"), "value": 8.0})
    return {
        "properties": {
            "updateTime": NOW.isoformat(),
            "temperature": {"uom": "wmoUnit:degC", "values": temps},
            "heatIndex": {"uom": "wmoUnit:degC", "values": [{"validTime": iso(start, "P7D"), "value": None}]},
            "windSpeed": {
                "uom": "wmoUnit:km_h-1",
                "values": [
                    {"validTime": iso(start, "P1D"), "value": 20},
                    {"validTime": iso(start + day, "P1D"), "value": 56},
                    {"validTime": iso(start + 2 * day, "P5D"), "value": 10},
                ],
            },
            "windGust": {
                "uom": "wmoUnit:km_h-1",
                "values": [
                    {"validTime": iso(start, "P1D"), "value": 50},
                    {"validTime": iso(start + day, "P1D"), "value": 72},
                    {"validTime": iso(start + 2 * day, "P5D"), "value": 15},
                ],
            },
            "quantitativePrecipitation": {
                "uom": "wmoUnit:mm",
                "values": [
                    # 4 x 6h blocks on day 1 adding to rain_mm
                    *[
                        {"validTime": iso(start + timedelta(hours=6 * k), "PT6H"), "value": rain_mm / 4}
                        for k in range(4)
                    ],
                    {"validTime": iso(start + day, "P6D"), "value": 0},
                ],
            },
            "probabilityOfPrecipitation": {
                "uom": "wmoUnit:percent",
                "values": [
                    {"validTime": iso(start, "P1D"), "value": 90 if rainy else 5},
                    {"validTime": iso(start + day, "P6D"), "value": 10},
                ],
            },
        }
    }


CHICAGO_MIDNIGHT = datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc)


def calm_gridpoint(start: datetime) -> dict:
    """A week with no rule hits: light wind, mild temperatures, no rain."""
    window = iso(start, "P7D")
    return {
        "properties": {
            "updateTime": NOW.isoformat(),
            "temperature": {"uom": "wmoUnit:degC", "values": [{"validTime": window, "value": 22}]},
            "windSpeed": {"uom": "wmoUnit:km_h-1", "values": [{"validTime": window, "value": 10}]},
            "windGust": {"uom": "wmoUnit:km_h-1", "values": [{"validTime": window, "value": 20}]},
            "quantitativePrecipitation": {"uom": "wmoUnit:mm", "values": [{"validTime": window, "value": 0}]},
        }
    }


def points_payload(grid_id: str, x: int, y: int, tz: str = "America/Chicago") -> dict:
    return {
        "properties": {
            "gridId": grid_id,
            "gridX": x,
            "gridY": y,
            "timeZone": tz,
            "forecastGridData": f"https://api.weather.gov/gridpoints/{grid_id}/{x},{y}",
            # One forecast zone/county per grid cell keeps alert matching easy to reason about.
            "forecastZone": f"https://api.weather.gov/zones/forecast/ZZZ{x % 1000:03d}",
            "county": f"https://api.weather.gov/zones/county/ZZC{x % 1000:03d}",
        }
    }


class FakeServices:
    """Routes requests to canned responses; counts calls; can be told to fail."""

    def __init__(self):
        self.calls: Counter[str] = Counter()
        self.fail_gridpoints = False
        self.slack_messages: list[dict] = []
        self.user_agents: set[str] = set()
        self.alerts: list[dict] = []  # GeoJSON features served by /alerts/active
        self.fail_alerts = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        path = url.path
        if url.host == "api.weather.gov":
            self.user_agents.add(request.headers.get("user-agent", ""))
            if path.startswith("/points/"):
                self.calls["points"] += 1
                lat, lon = (float(v) for v in path.removeprefix("/points/").split(","))
                if lon > 0:  # pretend anything east of Greenwich is outside coverage
                    return httpx.Response(404, json={"title": "Data Unavailable For Requested Point"})
                # Sites within 0.05 deg of each other share a grid cell.
                return httpx.Response(200, json=points_payload("LOT", round(lat * 20), round(lon * 20)))
            if path == "/alerts/active":
                self.calls["alerts"] += 1
                if self.fail_alerts:
                    return httpx.Response(503, json={"title": "Service Unavailable"})
                return httpx.Response(200, json={"type": "FeatureCollection", "features": self.alerts})
            if path.startswith("/zones/"):
                self.calls["zones"] += 1
                code = path.rsplit("/", 1)[1]
                # A 1x1 degree square "zone" around Chicago for any code.
                square = [[-88.2, 41.4], [-87.2, 41.4], [-87.2, 42.4], [-88.2, 42.4], [-88.2, 41.4]]
                return httpx.Response(200, json={"id": code, "geometry": {"type": "Polygon", "coordinates": [square]}})
            if path.startswith("/gridpoints/"):
                self.calls["gridpoints"] += 1
                if self.fail_gridpoints:
                    return httpx.Response(503, json={"title": "Service Unavailable"})
                # Grid x is latitude * 20: sites south of 30 N (e.g. Miami) get a dry, calm week.
                grid_x = int(path.rsplit("/", 1)[1].split(",")[0])
                if grid_x < 600:
                    return httpx.Response(200, json=calm_gridpoint(CHICAGO_MIDNIGHT))
                rainy = True
                return httpx.Response(200, json=make_gridpoint(CHICAGO_MIDNIGHT, rainy=rainy))
        if url.host == "geocoding.geo.census.gov":
            self.calls["census"] += 1
            address = url.params.get("address", "")
            if "nowhere" in address.lower():
                return httpx.Response(200, json={"result": {"addressMatches": []}})
            return httpx.Response(
                200,
                json={
                    "result": {
                        "addressMatches": [
                            {
                                "matchedAddress": "233 S WACKER DR, CHICAGO, IL, 60606",
                                "coordinates": {"x": -87.6359, "y": 41.8789},
                            }
                        ]
                    }
                },
            )
        if url.host == "hooks.slack.test":
            import json

            self.slack_messages.append(json.loads(request.content))
            return httpx.Response(200, text="ok")
        return httpx.Response(500, text=f"unexpected request {url}")


@pytest.fixture
def fake() -> FakeServices:
    return FakeServices()


@pytest.fixture
def http(fake: FakeServices) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(fake.handler))


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        data_dir=str(tmp_path / "data"),
        nws_user_agent="JobSiteRiskTests/1.0 (tests@example.com)",
        nws_retry_delay=0,
        company_name="Test Builders",
        slack_webhook_url="https://hooks.slack.test/services/T000/B000/XXX",
    )


@pytest.fixture
def client(settings: Settings, http: httpx.Client, monkeypatch) -> TestClient:
    # Freeze "now" for the risk report so fixture dates line up.
    import app.risk as risk

    real_summarize = risk.summarize
    monkeypatch.setattr(risk, "summarize", lambda layers, tz, days=7, now=None: real_summarize(layers, tz, days, NOW))
    with TestClient(create_app(settings, http)) as c:
        yield c
