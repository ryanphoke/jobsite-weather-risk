"""Request and response models for the HTTP API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Metric = Literal[
    "precip_in", "precip_chance_pct", "wind_mph", "gust_mph", "heat_index_f", "temp_max_f", "temp_min_f"
]
Operator = Literal[">", ">=", "<", "<="]
Severity = Literal["watch", "warning"]


class SiteCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    notes: str | None = None

    @model_validator(mode="after")
    def need_location(self) -> "SiteCreate":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Provide both latitude and longitude, or neither.")
        if self.latitude is None and not (self.address and self.address.strip()):
            raise ValueError("Provide an address or coordinates.")
        return self


class SiteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    notes: str | None = None
    active: bool | None = None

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


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    metric: Metric
    operator: Operator
    threshold: float
    severity: Severity = "warning"
    description: str | None = None
    enabled: bool = True


class RuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    metric: Metric | None = None
    operator: Operator | None = None
    threshold: float | None = None
    severity: Severity | None = None
    description: str | None = None
    enabled: bool | None = None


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
