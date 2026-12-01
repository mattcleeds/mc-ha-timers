"""Unit tests for MC Timers & Alarms models and time math."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.mc_ha_timers.models import (
    Alarm,
    NotificationChannel,
    Section,
    compute_next_alarm_datetime,
    format_duration_short,
    format_time_display,
    minutes_to_time,
    normalize_time_str,
    shift_time_str,
    time_to_minutes,
    to_title_case,
)


def test_to_title_case() -> None:
    assert to_title_case("sunday lunch") == "Sunday Lunch"
    assert to_title_case("meat out / veg on (oven 200)") == "Meat Out / Veg On (Oven 200)"
    assert to_title_case("chef's roast chicken") == "Chef's Roast Chicken"
    assert to_title_case("{name} is ready now") == "{name} Is Ready Now"
    assert to_title_case("   ") == ""


def test_normalize_time_str() -> None:
    assert normalize_time_str("9:05") == "09:05"
    assert normalize_time_str("13:45:00") == "13:45"
    assert normalize_time_str("00:00") == "00:00"
    assert normalize_time_str("23:59:59") == "23:59"

    with pytest.raises(ValueError):
        normalize_time_str("25:00")
    with pytest.raises(ValueError):
        normalize_time_str("invalid")


def test_shift_time_str_wrapping() -> None:
    assert shift_time_str("11:00", 30) == "11:30"
    assert shift_time_str("11:00", -45) == "10:15"
    assert shift_time_str("23:45", 30) == "00:15"
    assert shift_time_str("00:10", -20) == "23:50"
    assert minutes_to_time(time_to_minutes("13:30")) == "13:30"


def test_format_time_display() -> None:
    assert format_time_display("00:05", "12h") == "12:05 AM"
    assert format_time_display("09:30", "12h") == "9:30 AM"
    assert format_time_display("12:00", "12h") == "12:00 PM"
    assert format_time_display("13:45", "12h") == "1:45 PM"
    assert format_time_display("13:45", "24h") == "13:45"


def test_format_duration_short() -> None:
    assert format_duration_short(45) == "45s"
    assert format_duration_short(300) == "5m"
    assert format_duration_short(3900) == "1h 5m"


def test_compute_next_alarm_datetime_one_shot() -> None:
    tz = ZoneInfo("Europe/London")
    now = datetime(2026, 12, 1, 11, 0, 0, tzinfo=tz)  # Tuesday

    # Later today
    nxt = compute_next_alarm_datetime("12:30", [], now)
    assert nxt == datetime(2026, 12, 1, 12, 30, 0, tzinfo=tz)

    # Earlier today -> tomorrow
    nxt2 = compute_next_alarm_datetime("10:00", [], now)
    assert nxt2 == datetime(2026, 12, 2, 10, 0, 0, tzinfo=tz)

    # Exact current minute -> tomorrow
    nxt3 = compute_next_alarm_datetime("11:00", [], now)
    assert nxt3 == datetime(2026, 12, 2, 11, 0, 0, tzinfo=tz)


def test_compute_next_alarm_datetime_repeating() -> None:
    tz = ZoneInfo("Europe/London")
    # 2026-12-01 is a Tuesday (weekday == 1)
    now = datetime(2026, 12, 1, 11, 0, 0, tzinfo=tz)

    # Sunday only (weekday == 6) -> 2026-12-06
    nxt = compute_next_alarm_datetime("09:00", [6], now)
    assert nxt == datetime(2026, 12, 6, 9, 0, 0, tzinfo=tz)

    # Tuesday later today -> today
    nxt2 = compute_next_alarm_datetime("15:00", [1, 4], now)
    assert nxt2 == datetime(2026, 12, 1, 15, 0, 0, tzinfo=tz)


def test_dataclass_roundtrips() -> None:
    sec = Section(id="sec_1", name="Sunday Lunch", icon="mdi:silverware-fork-knife")
    assert Section.from_dict(sec.to_dict()) == sec

    alm = Alarm(
        id="alm_1",
        section_id="sec_1",
        name="Meat In",
        time="11:30:00",
        enabled=True,
        days=[6, 6],
        expose_entity=True,
    )
    assert alm.time == "11:30"
    assert alm.days == [6]
    assert Alarm.from_dict(alm.to_dict()) == alm

    ch = NotificationChannel(
        id="ch_1",
        name="Primary Phone",
        type="mobile_app",
        show_quick_toggle=True,
        config={"service": "mobile_app_phone_1", "repeating": True},
    )
    assert NotificationChannel.from_dict(ch.to_dict()) == ch
