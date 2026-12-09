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
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()
