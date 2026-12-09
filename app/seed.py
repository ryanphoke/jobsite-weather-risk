"""Load a demo portfolio of job sites: `python -m app.seed`.

The demo company has projects in a dozen U.S. metros so the map shows a mix of
weather, plus a highway corridor and a subdivision stored as outlines.
Coordinates are included so seeding works without the geocoder.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RiskRule, Site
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
        "Night paving, 32-mile corridor",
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


# Trade tags, so rules can target the work: a concrete pour cares about lows,
# paving about highs, tents and cranes about wind.
DEMO_TAGS = {
    "Harborview Apartments": ["roofing", "framing"],
    "Front Range Distribution Center": ["concrete", "crane"],
    "Lakeshore Office Tower": ["crane"],
    "Canalside Medical Clinic": ["concrete"],
    "Seaport Hotel Renovation": ["masonry"],
    "Trinity Grove Retail": ["paving"],
    "Desert Ridge School Addition": ["steel", "crane"],
    "Brickell Event Lawn": ["events"],
    "North Loop Townhomes": ["framing"],
    "Music Row Studio Build": ["landscaping"],
    "Wasatch Front Warehouse": ["concrete"],
    "Beltline Park Pavilion": ["landscaping"],
    "Buffalo Bayou Trail Restoration": ["landscaping", "grading"],
    "I-35 Corridor Resurfacing": ["paving"],
    "Prairie Ridge Subdivision": ["paving", "utilities"],
}

# Rules that only apply to sites with a matching tag.
DEMO_RULES = [
    dict(name="Too cold to pour", metric="temp_min_f", operator="<", threshold=40, severity="watch",
         tags=["concrete"], description="Below 40°F fresh concrete needs heated enclosures or blankets."),
    dict(name="Too cold to pave", metric="temp_max_f", operator="<", threshold=50, severity="watch",
         tags=["paving"], description="Hot-mix asphalt needs about 50°F and rising to compact properly."),
    dict(name="Tent wind limit", metric="gust_mph", operator=">", threshold=25, severity="watch",
         tags=["events"], description="Most event tents are rated for gusts of 25-35 mph."),
    dict(name="Crane wind limit", metric="wind_mph", operator=">", threshold=20, severity="watch",
         tags=["crane"], description="Check the crane's load chart; many limit lifts above 20 mph sustained."),
]


def seed_demo_extras(session: Session) -> tuple[int, int]:
    """Tag the demo sites and add the tag-scoped demo rules. Safe to run again."""
    tagged = 0
    for site in session.scalars(select(Site).where(Site.name.in_(DEMO_TAGS))):
        if not site.tags:
            site.tags = DEMO_TAGS[site.name]
            tagged += 1
    existing = set(session.scalars(select(RiskRule.name)))
    new_rules = [RiskRule(**rule) for rule in DEMO_RULES if rule["name"] not in existing]
    session.add_all(new_rules)
    session.commit()
    return tagged, len(new_rules)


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
        tagged, demo_rules = seed_demo_extras(session)
    print(f"Added {sites} demo sites, {rules} default rules, {demo_rules} tag-scoped rules; tagged {tagged} sites.")


if __name__ == "__main__":
    main()
