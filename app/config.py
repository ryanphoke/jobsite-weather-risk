"""Runtime settings, read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _list(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./jobsite_risk.db"

    # api.weather.gov needs no key, but asks every client for a descriptive
    # User-Agent with contact info so they can reach you if something goes wrong.
    nws_user_agent: str = "JobSiteRiskAPI/1.0 (set NWS_USER_AGENT to include your contact email)"
    forecast_ttl_minutes: int = 60
    nws_retry_delay: float = 1.0
    nws_max_workers: int = 6

    company_name: str = "Your Company"
    public_base_url: str = "http://localhost:8000"

    # Digest delivery (all optional)
    slack_webhook_url: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_starttls: bool = True
    digest_from: str | None = None
    digest_to: list[str] = field(default_factory=list)
    digest_send_time: str | None = None  # "HH:MM" to send automatically each day
    digest_timezone: str = "America/Chicago"
    digest_days: int = 7

    # --- GIS (rasters, alerts, flood zones). Raster features need GDAL; see README.
    data_dir: str = "./data"
    # "api": per-grid-cell JSON from api.weather.gov. "ndfd": sample the NDFD GRIB2
    # rasters with GDAL (falls back to the API for sites not yet sampled).
    forecast_source: str = "api"
    ndfd_root: str = "/vsis3/noaa-ndfd-pds/opnl/AR.conus"
    ndfd_max_age_hours: float = 6
    mrms_root: str = "/vsis3/noaa-mrms-pds/CONUS"
    mrms_product: str = "MultiSensor_QPE_01H_Pass2_00.00"
    mrms_bbox: str | None = None  # "minlon,minlat,maxlon,maxlat" to clip; default full CONUS
    site_buffer_m: float = 500
    gis_refresh_minutes: int = 0  # 0 = only on demand (POST /api/gis/refresh or CLI)
    tile_zooms: str = "3-8"
    alerts_enabled: bool = True
    alerts_ttl_minutes: int = 10
    alert_events_ignored: list[str] = field(
        default_factory=lambda: [
            "Air Quality Alert",
            "Rip Current Statement",
            "Beach Hazards Statement",
            "Small Craft Advisory",
            "Hydrologic Outlook",
        ]
    )
    flood_lookup: bool = True

    # Public demo: the map and every GET work, but nothing can be added, changed, deleted, or sent.
    read_only: bool = False
    fema_nfhl_url: str = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28/query"

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        return cls(
            database_url=env.get("DATABASE_URL", cls.database_url),
            nws_user_agent=env.get("NWS_USER_AGENT", cls.nws_user_agent),
            forecast_ttl_minutes=int(env.get("FORECAST_TTL_MINUTES", cls.forecast_ttl_minutes)),
            company_name=env.get("COMPANY_NAME", cls.company_name),
            public_base_url=env.get("PUBLIC_BASE_URL", cls.public_base_url).rstrip("/"),
            slack_webhook_url=env.get("SLACK_WEBHOOK_URL") or None,
            smtp_host=env.get("SMTP_HOST") or None,
            smtp_port=int(env.get("SMTP_PORT", cls.smtp_port)),
            smtp_user=env.get("SMTP_USER") or None,
            smtp_password=env.get("SMTP_PASSWORD") or None,
            smtp_starttls=_bool(env.get("SMTP_STARTTLS"), True),
            digest_from=env.get("DIGEST_FROM") or None,
            digest_to=_list(env.get("DIGEST_TO")),
            digest_send_time=env.get("DIGEST_SEND_TIME") or None,
            digest_timezone=env.get("DIGEST_TIMEZONE", cls.digest_timezone),
            digest_days=int(env.get("DIGEST_DAYS", cls.digest_days)),
            data_dir=env.get("DATA_DIR", cls.data_dir),
            forecast_source=env.get("FORECAST_SOURCE", cls.forecast_source).strip().lower(),
            ndfd_root=env.get("NDFD_ROOT", cls.ndfd_root),
            ndfd_max_age_hours=float(env.get("NDFD_MAX_AGE_HOURS", cls.ndfd_max_age_hours)),
            mrms_root=env.get("MRMS_ROOT", cls.mrms_root),
            mrms_product=env.get("MRMS_PRODUCT", cls.mrms_product),
            mrms_bbox=env.get("MRMS_BBOX") or None,
            site_buffer_m=float(env.get("SITE_BUFFER_M", cls.site_buffer_m)),
            gis_refresh_minutes=int(env.get("GIS_REFRESH_MINUTES", cls.gis_refresh_minutes)),
            tile_zooms=env.get("TILE_ZOOMS", cls.tile_zooms),
            alerts_enabled=_bool(env.get("ALERTS_ENABLED"), True),
            alerts_ttl_minutes=int(env.get("ALERTS_TTL_MINUTES", cls.alerts_ttl_minutes)),
            **({"alert_events_ignored": _list(env["ALERT_EVENTS_IGNORED"])} if "ALERT_EVENTS_IGNORED" in env else {}),
            flood_lookup=_bool(env.get("FLOOD_LOOKUP"), True),
            read_only=_bool(env.get("READ_ONLY"), False),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()
