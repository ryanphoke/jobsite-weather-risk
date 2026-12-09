"""The daily digest: "3 sites at risk this week", delivered to Slack and/or email.

Run once from the command line:

    python -m app.digest            # print the digest
    python -m app.digest --send     # print it and deliver to Slack/email

Or set DIGEST_SEND_TIME=06:30 and the API server sends it every morning.
"""

from __future__ import annotations

import argparse
import html
import logging
import smtplib
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.orm import sessionmaker

from app.config import Settings, get_settings
from app.risk import LEVEL_RANK, build_risk_report

log = logging.getLogger(__name__)

ICONS = {"warning": "🔴", "watch": "🟠"}
COLORS = {"warning": "#c62828", "watch": "#e07b00"}


@dataclass
class Digest:
    subject: str
    text: str
    html: str
    slack_text: str
    sites_at_risk: int
    sites_total: int
    sent_to: list[str] = field(default_factory=list)


def _day_label(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%a %b} {d.day}"


def _date_range(dates: list[str]) -> str:
    if not dates:
        return "this week"
    first, last = date.fromisoformat(dates[0]), date.fromisoformat(dates[-1])
    if first == last:
        return f"{first:%b} {first.day}"
    if first.month == last.month:
        return f"{first:%b} {first.day}–{last.day}"
    return f"{first:%b} {first.day} – {last:%b} {last.day}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def site_context(site: dict) -> str:
    """One short line of facts that change how to read the site's days, or "" if none."""
    facts = []
    flood = site.get("flood") or {}
    if flood.get("sfha"):
        if site.get("footprint"):
            facts.append(f"Part of the site is in FEMA flood zone {flood['zone']}")
        else:
            facts.append(f"In FEMA flood zone {flood['zone']} (100-year floodplain)")
    rain = ((site.get("observed_rain") or {}).get("72h") or {}).get("max_in")
    if rain is not None and rain >= 0.25:
        facts.append(f'{rain:.2f}" of rain already fell in the past 72 h')
    for alert in site.get("alerts") or []:
        facts.append(f"NWS {alert['event']} in effect")
    return " · ".join(facts)


def build_digest(report: dict, company_name: str = "", map_url: str | None = None) -> Digest:
    summary = report["summary"]
    total, at_risk = summary["sites_total"], summary["sites_at_risk"]
    span = _date_range(report["dates"])

    if at_risk:
        headline = f"{_plural(at_risk, 'site')} at risk this week"
    else:
        headline = f"All {_plural(total, 'site')} clear this week"
    prefix = f"{company_name}: " if company_name else ""
    subject = f"{prefix}{headline} ({span})"

    risky = [s for s in report["sites"] if s["level"] in LEVEL_RANK and s["level"] != "none"]
    risky.sort(key=lambda s: (-LEVEL_RANK[s["level"]], s["name"]))
    unavailable = [s for s in report["sites"] if s["level"] == "unavailable"]

    # Each risky site: list of (day label, level, [messages])
    sections = []
    for site in risky:
        days = [
            (_day_label(d["date"]), d["level"], [h["message"] for h in d["hits"]])
            for d in site["days"]
            if d["level"] != "none"
        ]
        sections.append((site, days))

    # Plain text (email body and console)
    lines = [f"Weather risk digest: {headline}", f"{span} · {_plural(total, 'job site')} checked", ""]
    for site, days in sections:
        where = f" ({site['address']})" if site.get("address") else ""
        lines.append(f"{ICONS[site['level']]} {site['name']}{where}")
        if context := site_context(site):
            lines.append(f"    {context}")
        for label, level, messages in days:
            lines.append(f"    {label} [{level.upper()}]: {'; '.join(messages)}")
        lines.append("")
    clear = summary["clear"]
    if clear:
        lines.append(f"✅ {_plural(clear, 'site')} clear all week.")
    if unavailable:
        names = ", ".join(s["name"] for s in unavailable)
        lines.append(f"⚪ No forecast available for: {names}")
    if map_url:
        lines.append(f"\nSee the map: {map_url}")
    text = "\n".join(lines).rstrip() + "\n"

    # Slack (mrkdwn)
    slack = [f"*{headline}* ({span}, {_plural(total, 'site')} checked)"]
    for site, days in sections:
        slack.append(f"\n{ICONS[site['level']]} *{site['name']}*")
        if context := site_context(site):
            slack.append(f"_{context}_")
        for label, level, messages in days:
            slack.append(f"• _{label}_: {'; '.join(messages)}")
    if clear:
        slack.append(f"\n✅ {_plural(clear, 'site')} clear all week.")
    if unavailable:
        slack.append(f"⚪ No forecast: {', '.join(s['name'] for s in unavailable)}")
    if map_url:
        slack.append(f"\n<{map_url}|Open the risk map>")
    slack_text = "\n".join(slack)

    # HTML email
    e = html.escape
    parts = [
        '<div style="font-family:Segoe UI,Helvetica,Arial,sans-serif;max-width:640px;color:#1f2933">',
        f'<h2 style="margin:0 0 4px">{e(headline)}</h2>',
        f'<p style="margin:0 0 16px;color:#52606d">{e(span)} · {_plural(total, "job site")} checked</p>',
    ]
    for site, days in sections:
        color = COLORS[site["level"]]
        parts.append(
            f'<div style="border-left:4px solid {color};padding:6px 12px;margin:0 0 12px">'
            f'<strong>{e(site["name"])}</strong>'
            + (f'<br><span style="color:#52606d">{e(site["address"])}</span>' if site.get("address") else "")
            + (f'<br><span style="color:#1d4f91;font-size:13px">{e(site_context(site))}</span>'
               if site_context(site) else "")
            + '<ul style="margin:6px 0 0;padding-left:18px">'
        )
        for label, level, messages in days:
            parts.append(
                f'<li><strong style="color:{COLORS[level]}">{e(label)}</strong>: {e("; ".join(messages))}</li>'
            )
        parts.append("</ul></div>")
    if clear:
        parts.append(f"<p>✅ {_plural(clear, 'site')} clear all week.</p>")
    if unavailable:
        parts.append(f"<p>⚪ No forecast available for: {e(', '.join(s['name'] for s in unavailable))}</p>")
    if map_url:
        parts.append(f'<p><a href="{e(map_url)}">Open the risk map</a></p>')
    parts.append('<p style="color:#9aa5b1;font-size:12px">Forecast and alerts: National Weather Service · Observed rain: NOAA MRMS · Flood zones: FEMA</p></div>')

    return Digest(
        subject=subject,
        text=text,
        html="".join(parts),
        slack_text=slack_text,
        sites_at_risk=at_risk,
        sites_total=total,
    )


def send_digest(digest: Digest, settings: Settings, http: httpx.Client) -> list[str]:
    """Deliver to every configured channel. Returns the channels that succeeded."""
    sent = []
    if settings.slack_webhook_url:
        response = http.post(settings.slack_webhook_url, json={"text": digest.slack_text}, timeout=20)
        response.raise_for_status()
        sent.append("slack")
    if settings.smtp_host and settings.digest_to:
        message = EmailMessage()
        message["Subject"] = digest.subject
        message["From"] = settings.digest_from or settings.smtp_user or "weather-risk@localhost"
        message["To"] = ", ".join(settings.digest_to)
        message.set_content(digest.text)
        message.add_alternative(digest.html, subtype="html")
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as smtp:
            if settings.smtp_starttls:
                smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password or "")
            smtp.send_message(message)
        sent.extend(f"email:{addr}" for addr in settings.digest_to)
    return sent


def run_digest(
    session_factory: sessionmaker, http: httpx.Client, settings: Settings, send: bool, days: int | None = None
) -> Digest:
    from app.nws import NWSClient

    with session_factory() as session:
        report = build_risk_report(session, NWSClient(session, http, settings), days or settings.digest_days)
    digest = build_digest(report, settings.company_name, f"{settings.public_base_url}/")
    if send:
        digest.sent_to = send_digest(digest, settings, http)
    return digest


def seconds_until(hhmm: str, tz_name: str, now: datetime | None = None) -> float:
    hour, minute = (int(part) for part in hhmm.split(":"))
    tz = ZoneInfo(tz_name)
    now = (now or datetime.now(tz)).astimezone(tz)
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


class DigestScheduler(threading.Thread):
    """Sends the digest once a day at DIGEST_SEND_TIME while the API is running."""

    def __init__(self, session_factory: sessionmaker, http: httpx.Client, settings: Settings):
        super().__init__(name="digest-scheduler", daemon=True)
        self.session_factory, self.http, self.settings = session_factory, http, settings
        self._stop_event = threading.Event()

    def run(self) -> None:
        while True:
            wait = seconds_until(self.settings.digest_send_time, self.settings.digest_timezone)
            log.info("Next digest in %.0f minutes", wait / 60)
            if self._stop_event.wait(wait):
                return
            try:
                digest = run_digest(self.session_factory, self.http, self.settings, send=True)
                log.info("Digest sent to %s: %s", digest.sent_to or "nobody (no channels set)", digest.subject)
            except Exception:  # keep the scheduler alive no matter what
                log.exception("Digest failed")

    def stop(self) -> None:
        self._stop_event.set()


def main() -> None:
    parser = argparse.ArgumentParser(description="Build (and optionally send) the job-site weather digest.")
    parser.add_argument("--send", action="store_true", help="deliver to the configured Slack/email channels")
    parser.add_argument("--days", type=int, default=None, help="days ahead to check (1-7)")
    args = parser.parse_args()

    from app.db import init_db, make_engine

    settings = get_settings()
    engine, session_factory = make_engine(settings.database_url)
    init_db(engine)
    with httpx.Client() as http:
        digest = run_digest(session_factory, http, settings, send=args.send, days=args.days)
    print(f"Subject: {digest.subject}\n")
    print(digest.text)
    if args.send:
        print(f"Sent to: {', '.join(digest.sent_to) or 'nothing (set SLACK_WEBHOOK_URL or SMTP_* and DIGEST_TO)'}")


if __name__ == "__main__":
    main()
