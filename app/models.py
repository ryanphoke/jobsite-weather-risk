"""Database tables: job sites, risk rules, NWS caches, alerts, and GIS results."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utcnow

# Store Python None as SQL NULL (not the JSON literal 'null'), so PostGIS
# expressions like COALESCE(ST_GeomFromGeoJSON(footprint::text), ...) work.
GeoJSON = JSON(none_as_null=True)


class Site(Base):
    __tablename__ = "sites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    # Optional site outline (GeoJSON Polygon/LineString in WGS84) for large or
    # linear jobs: subdivisions, pipelines, road corridors.
    footprint: Mapped[dict | None] = mapped_column(GeoJSON, nullable=True)

    # Free-form labels ("concrete", "events") that tag-scoped rules match against.
    tags: Mapped[list | None] = mapped_column(GeoJSON, nullable=True)

    # FEMA National Flood Hazard Layer lookup (see app/gis/flood.py)
    flood_zone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    flood_zone_subtype: Mapped[str | None] = mapped_column(String(120), nullable=True)
    flood_sfha: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    flood_geojson: Mapped[dict | None] = mapped_column(GeoJSON, nullable=True)
    flood_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RiskRule(Base):
    __tablename__ = "risk_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    metric: Mapped[str] = mapped_column(String(40))
    operator: Mapped[str] = mapped_column(String(2))
    threshold: Mapped[float] = mapped_column(Float)
    severity: Mapped[str] = mapped_column(String(10))  # "watch" or "warning"
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Only check sites carrying at least one of these tags; empty or null = every site.
    tags: Mapped[list | None] = mapped_column(GeoJSON, nullable=True)


class GridPoint(Base):
    """Cache of /points lookups: which NWS forecast grid cell and zones cover a coordinate.

    Grid assignments essentially never change, so these are kept indefinitely.
    """

    __tablename__ = "nws_points"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)  # "lat,lon" at 4 decimals
    grid_id: Mapped[str] = mapped_column(String(10))
    grid_x: Mapped[int] = mapped_column(Integer)
    grid_y: Mapped[int] = mapped_column(Integer)
    time_zone: Mapped[str] = mapped_column(String(64))
    forecast_grid_data_url: Mapped[str] = mapped_column(String(300))
    forecast_zone: Mapped[str | None] = mapped_column(String(10), nullable=True)  # e.g. ILZ104
    county_zone: Mapped[str | None] = mapped_column(String(10), nullable=True)  # e.g. ILC031
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    @property
    def grid_key(self) -> str:
        return f"{self.grid_id}/{self.grid_x},{self.grid_y}"

    @property
    def zone_codes(self) -> set[str]:
        return {code for code in (self.forecast_zone, self.county_zone) if code}


class ForecastCache(Base):
    """Cached forecast layers.

    Keys: "BOU/62,61" for an api.weather.gov grid cell (shared by every site in
    the cell), or "ndfd/site/7" for layers sampled from NDFD rasters.
    """

    __tablename__ = "nws_forecasts"

    grid_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    layers: Mapped[dict] = mapped_column(JSON)
    update_time: Mapped[str | None] = mapped_column(String(40), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SiteRainfall(Base):
    """Observed rainfall over each site from MRMS radar rasters (zonal statistics)."""

    __tablename__ = "site_rainfall"

    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), primary_key=True)
    window_hours: Mapped[int] = mapped_column(Integer, primary_key=True)
    max_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    mean_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    pixels: Mapped[int] = mapped_column(Integer, default=0)
    hours_used: Mapped[int] = mapped_column(Integer, default=0)
    period_start: Mapped[datetime] = mapped_column(DateTime)
    period_end: Mapped[datetime] = mapped_column(DateTime)
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class NwsAlert(Base):
    """Active NWS watches, warnings, and advisories.

    On PostGIS, a ``geom`` column (added in app/db.py) mirrors ``geometry`` for
    spatial joins. Most alerts have no polygon and are matched by zone code (``ugc``).
    """

    __tablename__ = "nws_alerts"

    id: Mapped[str] = mapped_column(String(200), primary_key=True)
    event: Mapped[str] = mapped_column(String(120))
    severity: Mapped[str] = mapped_column(String(20))
    headline: Mapped[str | None] = mapped_column(Text, nullable=True)
    onset: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ends: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ugc: Mapped[list] = mapped_column(JSON, default=list)
    geometry: Mapped[dict | None] = mapped_column(GeoJSON, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class NwsZone(Base):
    """Simplified outlines of NWS forecast zones and counties, for drawing zone-based alerts."""

    __tablename__ = "nws_zones"

    code: Mapped[str] = mapped_column(String(10), primary_key=True)
    geometry: Mapped[dict | None] = mapped_column(GeoJSON, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AppMeta(Base):
    """Small key/value store: rules version, last GIS refresh status, alert fetch time."""

    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
