"""Database tables: job sites, risk rules, and the two NWS caches."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utcnow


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


class GridPoint(Base):
    """Cache of /points lookups: which NWS forecast grid cell covers a coordinate.

    Grid assignments essentially never change, so these are kept indefinitely.
    """

    __tablename__ = "nws_points"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)  # "lat,lon" at 4 decimals
    grid_id: Mapped[str] = mapped_column(String(10))
    grid_x: Mapped[int] = mapped_column(Integer)
    grid_y: Mapped[int] = mapped_column(Integer)
    time_zone: Mapped[str] = mapped_column(String(64))
    forecast_grid_data_url: Mapped[str] = mapped_column(String(300))
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    @property
    def grid_key(self) -> str:
        return f"{self.grid_id}/{self.grid_x},{self.grid_y}"


class ForecastCache(Base):
    """Cache of raw gridpoint forecast layers, one row per NWS grid cell.

    Several job sites in the same 2.5 km grid cell share one cached forecast.
    """

    __tablename__ = "nws_forecasts"

    grid_key: Mapped[str] = mapped_column(String(40), primary_key=True)  # "BOU/62,61"
    layers: Mapped[dict] = mapped_column(JSON)
    update_time: Mapped[str | None] = mapped_column(String(40), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
