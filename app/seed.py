"""Load a demo portfolio of job sites: `python -m app.seed`.

The demo company has projects in a dozen U.S. metros so the map shows a mix of
weather, plus a highway corridor and a subdivision stored as outlines.
Coordinates are included so seeding works without the geocoder.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Site
from app.risk import seed_default_rules

DEMO_SITES = [
    ("Harborview Apartments", "Seattle, WA", 47.6097, -122.3331, "6-story wood frame, roofing in progress"),
    ("Front Range Distribution Center", "Denver, CO", 39.7817, -104.8806, "Tilt-up panels, crane on site"),
    ("Lakeshore Office Tower", "Chicago, IL", 41.8864, -87.6186, "Curtain wall install, tower crane"),
    ("Canalside Medical Clinic", "Buffalo, NY", 42.8768, -78.8781, "Foundation pour scheduled"),
    ("Seaport Hotel Renovation", "Boston, MA", 42.3505, -71.0437, "Exterior masonry"),
    ("Trinity Grove Retail", "Dallas, TX", 32.7710, -96.8270, "Site grading and paving"),
    ("Desert Ridge School Addition", "Phoenix, AZ", 33.6780, -111.9760, "Steel erection"),
    ("Brickell Event Lawn", "Miami, FL", 25.7617, -80.1918, "Outdoor event tents, Saturday"),
    ("North Loop Townhomes", "Minneapolis, MN", 44.9880, -93.2740, "Framing, winter enclosure"),
    ("Music Row Studio Build", "Nashville, TN", 36.1490, -86.7920, "Landscaping and irrigation"),
    ("Wasatch Front Warehouse", "Salt Lake City, UT", 40.7608, -111.8910, "Concrete slab pour"),
    ("Beltline Park Pavilion", "Atlanta, GA", 33.7700, -84.3640, "Landscaping, open-air structure"),
    ("Buffalo Bayou Trail Restoration", "Houston, TX", 29.7620, -95.3800, "Grading and plantings along the bayou"),
]

# Large and linear jobs, stored with an outline: the forecast is checked
# against every grid cell they touch, and radar rain over their whole area.
DEMO_FOOTPRINTS = [
    (
        "I-35 Corridor Resurfacing",
        "I-35, Hillsboro to Waco, TX",
        "Night paving, 35-mile corridor",
        {"type": "LineString", "coordinates": [
            [-97.1250, 32.0110], [-97.1180, 31.8330], [-97.1450, 31.6560], [-97.1360, 31.5490],
        ]},
    ),
    (
        "Prairie Ridge Subdivision",
        "Castle Rock, CO",
        "120 lots, site utilities and paving",
        {"type": "Polygon", "coordinates": [[
            [-104.8900, 39.3900], [-104.8500, 39.3900], [-104.8500, 39.4150],
            [-104.8900, 39.4150], [-104.8900, 39.3900],
        ]]},
    ),
]


def seed_demo_sites(session: Session) -> int:
    if session.scalar(select(Site.id).limit(1)) is not None:
        return 0
    from app.gis.geo import representative_point

    session.add_all(
        Site(name=name, address=address, latitude=lat, longitude=lon, notes=notes)
        for name, address, lat, lon, notes in DEMO_SITES
    )
    for name, address, notes, footprint in DEMO_FOOTPRINTS:
        lat, lon = representative_point(footprint)
        session.add(Site(name=name, address=address, latitude=lat, longitude=lon, notes=notes, footprint=footprint))
    session.commit()
    return len(DEMO_SITES) + len(DEMO_FOOTPRINTS)


def main() -> None:
    from app.config import get_settings
    from app.db import init_db, make_engine

    engine, session_factory = make_engine(get_settings().database_url)
    init_db(engine)
    with session_factory() as session:
        rules = seed_default_rules(session)
        sites = seed_demo_sites(session)
    print(f"Added {sites} demo sites and {rules} default rules.")


if __name__ == "__main__":
    main()
