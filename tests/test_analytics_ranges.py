"""services/analytics range helpers (specs/005-sending-analytics research R4): UTC days with today included, every day
listed, a campaign's "all" starting at its creation, and the campaign's time zone for the hour chart."""

from datetime import UTC, date, datetime

import pytest

from services.analytics import campaign_range, campaign_zone, day_range, days_between

NOW = datetime(2026, 11, 28, 15, 30, tzinfo=UTC)


def test_seven_days_end_today() -> None:
    assert day_range(7, NOW) == (date(2026, 11, 22), date(2026, 11, 28))


def test_a_utc_day_not_the_local_one() -> None:
    # 23:30 in New York on the 27th is already the 28th in UTC.
    late = datetime(2026, 11, 28, 4, 30, tzinfo=UTC)
    assert day_range(1, late) == (date(2026, 11, 28), date(2026, 11, 28))


def test_month_and_year_boundaries() -> None:
    assert day_range(14, datetime(2026, 3, 3, tzinfo=UTC)) == (date(2026, 2, 18), date(2026, 3, 3))
    assert day_range(30, datetime(2027, 1, 5, tzinfo=UTC)) == (date(2026, 12, 7), date(2027, 1, 5))


def test_days_between_lists_every_date() -> None:
    days = days_between(date(2026, 12, 30), date(2027, 1, 2))
    assert days == [date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 2)]
    assert days_between(date(2026, 1, 1), date(2026, 1, 1)) == [date(2026, 1, 1)]


def test_campaign_ranges() -> None:
    created = datetime(2026, 9, 1, 23, 0, tzinfo=UTC)
    assert campaign_range("7d", created, NOW) == (date(2026, 11, 22), date(2026, 11, 28))
    assert campaign_range("30d", created, NOW) == (date(2026, 10, 30), date(2026, 11, 28))
    assert campaign_range("all", created, NOW) == (date(2026, 9, 1), date(2026, 11, 28))


def test_all_for_a_campaign_made_today_is_one_day() -> None:
    assert campaign_range("all", datetime(2026, 11, 28, 9, tzinfo=UTC), NOW) == (date(2026, 11, 28), date(2026, 11, 28))


def test_an_unknown_range_is_refused() -> None:
    with pytest.raises(ValueError):
        campaign_range("14d", NOW, NOW)


def test_the_zone_from_either_schedule_shape() -> None:
    assert campaign_zone({"timezone": "America/Chicago", "start": "09:00", "end": "17:00", "days": [1, 2, 3]}) == "America/Chicago"
    assert campaign_zone({"timezone": "Europe/London", "hours": {"1": {"start": "09:00", "end": "17:00"}}}) == "Europe/London"


def test_a_missing_or_broken_zone_falls_back() -> None:
    assert campaign_zone({}) == "America/New_York"  # the default schedule's zone, as the sending window reads it
    assert campaign_zone({"timezone": "Not/AZone", "start": "09:00", "end": "17:00", "days": [1]}) == "UTC"
