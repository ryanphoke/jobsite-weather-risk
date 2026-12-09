from datetime import date, datetime, timedelta, timezone

import pytest

from app.forecast import convert, parse_duration, parse_valid_time, summarize
from tests.conftest import CHICAGO_MIDNIGHT, NOW, make_gridpoint


@pytest.mark.parametrize(
    "text, expected",
    [
        ("PT1H", timedelta(hours=1)),
        ("PT6H", timedelta(hours=6)),
        ("P1D", timedelta(days=1)),
        ("P2DT6H", timedelta(days=2, hours=6)),
        ("PT30M", timedelta(minutes=30)),
    ],
)
def test_parse_duration(text, expected):
    assert parse_duration(text) == expected


@pytest.mark.parametrize("text", ["", "P", "PT", "1H", "P1W"])
def test_parse_duration_rejects_garbage(text):
    with pytest.raises(ValueError):
        parse_duration(text)


def test_parse_valid_time():
    start, duration = parse_valid_time("2026-12-08T06:00:00+00:00/PT6H")
    assert start == datetime(2026, 12, 8, 6, tzinfo=timezone.utc)
    assert duration == timedelta(hours=6)


def test_unit_conversions():
    assert convert(0, "wmoUnit:degC", "temp") == 32
    assert convert(100, "wmoUnit:degC", "temp") == pytest.approx(212)
    assert convert(25.4, "wmoUnit:mm", "length") == pytest.approx(1.0)
    assert convert(100, "wmoUnit:km_h-1", "speed") == pytest.approx(62.1371)
    assert convert(10, "wmoUnit:m_s-1", "speed") == pytest.approx(22.36936)
    with pytest.raises(ValueError):
        convert(1, "wmoUnit:furlongs", "length")


def test_summarize_daily_values():
    days = summarize(make_gridpoint(CHICAGO_MIDNIGHT)["properties"], "America/Chicago", 7, NOW)
    assert [d.date for d in days] == [date(2026, 12, 7) + timedelta(days=i) for i in range(7)]

    day1, day2, day3 = days[:3]
    assert day1.precip_in == pytest.approx(1.5)
    assert day1.precip_chance_pct == 90
    assert day1.gust_mph == pytest.approx(31.07, abs=0.01)
    assert day2.wind_mph == pytest.approx(34.8, abs=0.1)
    assert day2.precip_in == 0
    assert day3.temp_min_f == pytest.approx(21.2)
    assert day3.temp_max_f == pytest.approx(46.4)
    # No heat index reported in winter: falls back to the high temperature.
    assert day1.heat_index_f == day1.temp_max_f


def test_summarize_splits_interval_across_local_midnight():
    # 12 mm over 6 hours from 03:00 to 09:00 UTC = 21:00-03:00 in Chicago:
    # half falls late on Dec 7 local time, half early on Dec 8.
    layers = {
        "quantitativePrecipitation": {
            "uom": "wmoUnit:mm",
            "values": [{"validTime": "2026-12-08T03:00:00+00:00/PT6H", "value": 12}],
        }
    }
    days = summarize(layers, "America/Chicago", 7, NOW)
    by_date = {d.date: d.precip_in for d in days}
    assert by_date[date(2026, 12, 7)] == pytest.approx(6 / 25.4)
    assert by_date[date(2026, 12, 8)] == pytest.approx(6 / 25.4)


def test_summarize_ignores_days_outside_window_and_bad_entries():
    layers = {
        "windSpeed": {
            "uom": "wmoUnit:km_h-1",
            "values": [
                {"validTime": "2026-12-01T00:00:00+00:00/PT1H", "value": 999},  # past
                {"validTime": "garbage", "value": 999},
                {"validTime": "2026-12-08T18:00:00+00:00/PT1H", "value": None},
                {"validTime": "2026-12-08T18:00:00+00:00/PT1H", "value": 16.09},
            ],
        }
    }
    days = summarize(layers, "America/Chicago", 7, NOW)
    assert len(days) == 1
    assert days[0].date == date(2026, 12, 8)
    assert days[0].wind_mph == pytest.approx(10, abs=0.01)
    assert days[0].precip_in is None  # no rain data is "unknown", not zero


def test_summarize_bad_timezone_falls_back_to_utc():
    days = summarize(make_gridpoint(CHICAGO_MIDNIGHT)["properties"], "Not/AZone", 3, NOW)
    assert len(days) == 3
