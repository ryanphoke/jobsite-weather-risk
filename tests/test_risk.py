from datetime import date

from app.forecast import DaySummary
from app.models import RiskRule
from app.risk import DEFAULT_RULES, collapse_hits, evaluate_day, worst_level


def rules():
    return [RiskRule(id=i + 1, enabled=True, **r) for i, r in enumerate(DEFAULT_RULES)]


def test_heavy_rain_triggers_warning_and_watch():
    day = DaySummary(date=date(2026, 12, 8), precip_in=1.3)
    hits = evaluate_day(day, rules())
    assert [h.rule_name for h in hits] == ["Heavy rain", "Wet day"]
    assert hits[0].severity == "warning"
    assert hits[0].message == "Rainfall 1.30 in (limit > 1.00 in)"

    collapsed = collapse_hits(hits)
    assert [(h.rule_name, h.also) for h in collapsed] == [("Heavy rain", ["Wet day"])]


def test_collapse_keeps_most_extreme_limit_and_separate_directions():
    tagged = RiskRule(id=99, enabled=True, name="Too cold to pour", metric="temp_min_f", operator="<",
                      threshold=40, severity="watch")
    hot = RiskRule(id=98, enabled=True, name="Warm night", metric="temp_min_f", operator=">",
                   threshold=10, severity="watch")
    hits = evaluate_day(DaySummary(date=date(2026, 12, 8), temp_min_f=19), [tagged, *rules(), hot])
    collapsed = collapse_hits(hits)
    assert sorted((h.rule_name, h.also) for h in collapsed) == [
        ("Hard freeze", ["Too cold to pour"]), ("Warm night", []),
    ]
    freeze = next(h for h in collapsed if h.rule_name == "Hard freeze")
    assert freeze.to_dict()["also_matched"] == ["Too cold to pour"]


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


def test_extend_rain_continues_ndfd_with_api_rain_after_day_3():
    from datetime import datetime, timezone

    from app.nws import SiteForecast
    from app.risk import extend_rain

    t0 = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
    ndfd = SiteForecast("ndfd", "UTC", {
        "quantitativePrecipitation": {"uom": "wmoUnit:mm", "values": [
            {"validTime": "2026-12-09T12:00:00+00:00/PT6H", "value": 2.0},
            {"validTime": "2026-12-09T18:00:00+00:00/PT6H", "value": 4.0},
        ]},
        "windGust": {"uom": "wmoUnit:km_h-1", "values": []},
    }, t0, False, source="ndfd")
    api = SiteForecast("API/1,1", "UTC", {
        "quantitativePrecipitation": {"uom": "wmoUnit:mm", "values": [
            {"validTime": "2026-12-09T12:00:00+00:00/PT6H", "value": 9.0},   # covered by NDFD: dropped
            {"validTime": "2026-12-09T21:00:00+00:00/PT6H", "value": 6.0},   # straddles: half kept
            {"validTime": "2026-12-10T03:00:00+00:00/PT6H", "value": 1.0},   # after: kept
        ]},
    }, t0, False)

    merged = extend_rain(ndfd, api)
    values = merged.layers["quantitativePrecipitation"]["values"]
    assert merged.source == "ndfd+api"
    assert values[2] == {"validTime": "2026-12-10T00:00:00+00:00/PT3H", "value": 3.0}
    assert values[3]["value"] == 1.0 and len(values) == 4
    assert "windGust" in merged.layers
    assert extend_rain(ndfd, SiteForecast("x", "UTC", {}, t0, False)) is ndfd
