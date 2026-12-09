"""Request and response models for the HTTP API."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.gis.geo import GeometryError, validate_footprint

Metric = Literal[
    "precip_in", "precip_chance_pct", "wind_mph", "gust_mph", "heat_index_f", "temp_max_f", "temp_min_f",
    "observed_rain_24h_in", "observed_rain_72h_in",
]

FOOTPRINT_HELP = (
    "Optional site outline as a GeoJSON geometry (Polygon, MultiPolygon, LineString, or "
    "MultiLineString, WGS84 lon/lat), for large or linear jobs like subdivisions and pipelines."
)


def _check_footprint(value: dict | None) -> dict | None:
    if value is None:
        return None
    try:
        return validate_footprint(value)
    except GeometryError as exc:
        raise ValueError(str(exc)) from exc


TAG_RE = re.compile(r"^[a-z0-9][a-z0-9 _-]{0,39}$")


def _check_tags(value: list[str] | None) -> list[str] | None:
    """Lowercase, trim, de-duplicate; letters, digits, spaces, - and _ only."""
    if value is None:
        return None
    tags = []
    for raw in value:
        tag = " ".join(str(raw).split()).lower()
        if not TAG_RE.match(tag):
            raise ValueError(f"Tag {raw!r} must be 1-40 letters, digits, spaces, '-' or '_'")
        if tag not in tags:
            tags.append(tag)
    if len(tags) > 20:
        raise ValueError("At most 20 tags")
    return tags


SITE_TAGS_HELP = 'Labels such as "concrete" or "events". Rules with tags only check sites that share one.'
RULE_TAGS_HELP = "Only check sites with at least one of these tags. Empty or omitted: every site."

Operator = Literal[">", ">=", "<", "<="]
Severity = Literal["watch", "warning"]


class SiteCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    notes: str | None = None
    footprint: dict | None = Field(default=None, description=FOOTPRINT_HELP)
    tags: list[str] = Field(default_factory=list, description=SITE_TAGS_HELP)

    @field_validator("footprint")
    @classmethod
    def valid_footprint(cls, value: dict | None) -> dict | None:
        return _check_footprint(value)

    @field_validator("tags")
    @classmethod
    def valid_tags(cls, value: list[str] | None) -> list[str] | None:
        return _check_tags(value)

    @model_validator(mode="after")
    def need_location(self) -> "SiteCreate":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Provide both latitude and longitude, or neither.")
        if self.latitude is None and not (self.address and self.address.strip()) and not self.footprint:
            raise ValueError("Provide an address, coordinates, or a footprint.")
        return self


class SiteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    notes: str | None = None
    active: bool | None = None
    footprint: dict | None = Field(default=None, description=FOOTPRINT_HELP + " Send null to remove it.")
    tags: list[str] | None = Field(default=None, description=SITE_TAGS_HELP + " Replaces the current tags.")

    @field_validator("footprint")
    @classmethod
    def valid_footprint(cls, value: dict | None) -> dict | None:
        return _check_footprint(value)

    @field_validator("tags")
    @classmethod
    def valid_tags(cls, value: list[str] | None) -> list[str] | None:
        return _check_tags(value)

    @model_validator(mode="after")
    def coords_together(self) -> "SiteUpdate":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Provide both latitude and longitude, or neither.")
        return self


class SiteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    address: str | None
    latitude: float
    longitude: float
    notes: str | None
    active: bool
    created_at: datetime
    footprint: dict | None = None
    flood_zone: str | None = None
    flood_sfha: bool | None = None
    tags: list[str] = []

    @field_validator("tags", mode="before")
    @classmethod
    def none_is_empty(cls, value):
        return value or []


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    metric: Metric
    operator: Operator
    threshold: float
    severity: Severity = "warning"
    description: str | None = None
    enabled: bool = True
    tags: list[str] = Field(default_factory=list, description=RULE_TAGS_HELP)

    @field_validator("tags")
    @classmethod
    def valid_tags(cls, value: list[str] | None) -> list[str] | None:
        return _check_tags(value)


class RuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    metric: Metric | None = None
    operator: Operator | None = None
    threshold: float | None = None
    severity: Severity | None = None
    description: str | None = None
    enabled: bool | None = None
    tags: list[str] | None = Field(default=None, description=RULE_TAGS_HELP + " Send [] to apply to every site.")

    @field_validator("tags")
    @classmethod
    def valid_tags(cls, value: list[str] | None) -> list[str] | None:
        return _check_tags(value)


class GeocodeRequest(BaseModel):
    address: str = Field(min_length=3, max_length=500)


class GeocodeOut(BaseModel):
    matched_address: str
    latitude: float
    longitude: float


class DigestOut(BaseModel):
    subject: str
    text: str
    html: str
    sites_at_risk: int
    sites_total: int
    sent_to: list[str] = []
