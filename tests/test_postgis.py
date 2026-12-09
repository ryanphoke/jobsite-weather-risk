"""PostGIS integration: the alert/site spatial join runs as SQL against a real database.

Runs when POSTGIS_TEST_URL is set (``docker compose run --rm test`` sets it).
"""

import os
from dataclasses import replace

import pytest

URL = os.environ.get("POSTGIS_TEST_URL")
pytestmark = pytest.mark.skipif(not URL, reason="POSTGIS_TEST_URL not set")


@pytest.fixture
def pg_client(settings, http, monkeypatch):
    from fastapi.testclient import TestClient

    import app.risk as risk
    from app.db import Base, make_engine
    from app.main import create_app
    from tests.conftest import NOW

    engine, _ = make_engine(URL)
    from sqlalchemy import text

    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS nws_alerts, nws_zones, site_rainfall CASCADE"))
    Base.metadata.drop_all(engine)
    engine.dispose()

    real = risk.summarize
    monkeypatch.setattr(risk, "summarize", lambda layers, tz, days=7, now=None: real(layers, tz, days, NOW))
    with TestClient(create_app(replace(settings, database_url=URL), http)) as c:
        yield c


def test_postgis_enabled_and_spatial_join(pg_client, fake):
    from sqlalchemy import text

    from app.db import has_postgis
    from tests.test_alerts import MIAMI, MIAMI_BOX, alert

    fake.alerts = [
        alert("poly", "Flood Advisory", "Moderate", geometry={"type": "Polygon", "coordinates": MIAMI_BOX}),
        # A self-intersecting "bowtie": ST_MakeValid must cope.
        alert("bowtie", "Wind Advisory", "Minor", geometry={"type": "Polygon", "coordinates": [
            [[-80.3, 25.70], [-80.0, 25.85], [-80.0, 25.70], [-80.3, 25.85], [-80.3, 25.70]]]}),
    ]
    pg_client.post("/api/sites", json=MIAMI)
    footprint = {"type": "Polygon", "coordinates": [[[-80.5, 25.0], [-80.45, 25.0], [-80.45, 25.05], [-80.5, 25.05], [-80.5, 25.0]]]}
    pg_client.post("/api/sites", json={"name": "Outside Everything", "footprint": footprint})

    report = pg_client.get("/api/risks").json()
    sites = {s["name"]: s for s in report["sites"]}
    assert {a["event"] for a in sites["Brickell Event Lawn"]["alerts"]} == {"Flood Advisory", "Wind Advisory"}
    assert sites["Outside Everything"]["alerts"] == []

    with pg_client.app.state.session_factory() as session:
        assert has_postgis(session)
        geoms = session.execute(text("SELECT count(*) FROM nws_alerts WHERE geom IS NOT NULL AND ST_IsValid(geom)")).scalar()
        assert geoms == 2
        index = session.execute(text("SELECT indexdef FROM pg_indexes WHERE indexname = 'nws_alerts_geom_idx'")).scalar()
        assert "gist" in index.lower()
