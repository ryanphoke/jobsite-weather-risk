from datetime import date

from app.forecast import DaySummary
from app.models import RiskRule
from app.risk import DEFAULT_RULES, evaluate_day, worst_level


def rules():
    return [RiskRule(id=i + 1, enabled=True, **r) for i, r in enumerate(DEFAULT_RULES)]


def test_heavy_rain_triggers_warning_and_watch():
    day = DaySummary(date=date(2026, 12, 8), precip_in=1.3)
    hits = evaluate_day(day, rules())
    assert [h.rule_name for h in hits] == ["Heavy rain", "Wet day"]
    assert hits[0].severity == "warning"
    assert hits[0].message == "Rainfall 1.30 in (limit > 1.00 in)"


def test_threshold_is_exclusive_at_display_precision():
    # 1.004 in displays as "1.00 in" and should not trip "> 1 in".
    hits = evaluate_day(DaySummary(date=date(2026, 12, 8), precip_in=1.004), rules())
    assert [h.rule_name for h in hits] == ["Wet day"]


def test_wind_heat_freeze():
    day = DaySummary(
        date=date(2026, 7, 8), wind_mph=31, gust_mph=38, heat_index_f=104, temp_min_f=72, temp_max_f=96
    )
    names = {h.rule_name for h in evaluate_day(day, rules())}
    assert names == {"High winds", "Dangerous heat"}

    cold = DaySummary(date=date(2026, 12, 8), temp_min_f=18)
    hits = evaluate_day(cold, rules())
    assert [h.message for h in hits] == ["Low temperature 18°F (limit < 25°F)"]


def test_missing_values_and_disabled_rules_are_skipped():
    rs = rules()
    rs[0].enabled = False  # Heavy rain off
    day = DaySummary(date=date(2026, 12, 8), precip_in=2.0)  # everything else None
    assert [h.rule_name for h in evaluate_day(day, rs)] == ["Wet day"]


def test_worst_level():
    assert worst_level([]) == "none"
    assert worst_level(["none", "watch"]) == "watch"
    assert worst_level(["watch", "warning", "none"]) == "warning"
