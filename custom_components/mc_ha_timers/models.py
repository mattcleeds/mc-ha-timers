"""Data models and time helpers for MC Timers & Alarms."""

from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .const import (
    CHANNEL_TYPE_MOBILE_APP,
    CHANNEL_TYPE_NOTIFY_ENTITY,
    CHANNEL_TYPES,
    DEFAULT_SECTION_SORT,
    DEFAULT_SNOOZE_MINUTES,
    DEFAULT_TIME_FORMAT,
    SECTION_SORT_OPTIONS,
)

_TITLE_TOKEN_RE = re.compile(r"(\{[^}]+\})|([A-Za-z]+(?:['’][A-Za-z]+)*)")


def to_title_case(value: str) -> str:
    """Convert text to Title Case while preserving apostrophes and {placeholders}."""
    cleaned = value.strip()
    if not cleaned:
        return ""

    def _replace(match: re.Match[str]) -> str:
        if match.group(1):
            return match.group(1)
        word = match.group(2)
        return word[0].upper() + word[1:]

    return _TITLE_TOKEN_RE.sub(_replace, cleaned)


def new_id(prefix: str = "") -> str:
    """Generate a compact unique ID."""
    token = uuid.uuid4().hex[:10]
    return f"{prefix}_{token}" if prefix else token


def normalize_time_str(value: str) -> str:
    """Validate and normalize a time string ('HH:MM' or 'HH:MM:SS') to 'HH:MM'."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid time value: {value!r}")
    parts = value.strip().split(":")
    if len(parts) not in (2, 3):
        raise ValueError(f"Invalid time format (expected HH:MM): {value!r}")
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError as err:
        raise ValueError(f"Invalid time numbers: {value!r}") from err
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Time out of range: {value!r}")
    return f"{hour:02d}:{minute:02d}"


def time_to_minutes(time_str: str) -> int:
    """Convert 'HH:MM' to minutes since midnight (0..1439)."""
    norm = normalize_time_str(time_str)
    hour, minute = norm.split(":")
    return int(hour) * 60 + int(minute)


def minutes_to_time(total_minutes: int) -> str:
    """Convert minutes since midnight (wrapping 24h) to 'HH:MM'."""
    wrapped = total_minutes % 1440
    hour, minute = divmod(wrapped, 60)
    return f"{hour:02d}:{minute:02d}"


def shift_time_str(time_str: str, delta_minutes: int) -> str:
    """Shift an 'HH:MM' string by delta_minutes, wrapping cleanly across midnight."""
    return minutes_to_time(time_to_minutes(time_str) + int(delta_minutes))


def format_time_display(time_str: str, time_format: str = DEFAULT_TIME_FORMAT) -> str:
    """Format 'HH:MM' for human-readable display (12h or 24h, cross-platform safe)."""
    norm = normalize_time_str(time_str)
    hour, minute = (int(p) for p in norm.split(":"))
    if time_format == "24h":
        return f"{hour:02d}:{minute:02d}"
    suffix = "AM" if hour < 12 else "PM"
    hour_12 = hour % 12
    if hour_12 == 0:
        hour_12 = 12
    return f"{hour_12}:{minute:02d} {suffix}"


def format_datetime_display(dt: datetime, time_format: str = DEFAULT_TIME_FORMAT) -> str:
    """Format a timezone-aware local datetime's clock time."""
    return format_time_display(f"{dt.hour:02d}:{dt.minute:02d}", time_format)


def format_duration_short(seconds: int) -> str:
    """Format a duration in seconds like '5m', '1h 15m', or '45s'."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if secs or not parts:
        parts.append(f"{secs}s")
    return " ".join(parts)


def compute_next_alarm_datetime(
    time_str: str,
    days: list[int],
    now_local: datetime,
) -> datetime:
    """Compute the next local timezone-aware datetime an alarm should fire.

    Args:
        time_str: 'HH:MM' in local time.
        days: List of weekdays (0=Mon..6=Sun). Empty means one-shot (next occurrence).
        now_local: Current timezone-aware local datetime.
    """
    norm = normalize_time_str(time_str)
    hour, minute = (int(p) for p in norm.split(":"))
    valid_days = sorted({int(d) for d in days if 0 <= int(d) <= 6})

    base_date = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)

    if not valid_days:
        if base_date > now_local:
            return base_date
        return base_date + timedelta(days=1)

    for offset in range(8):
        candidate = base_date + timedelta(days=offset)
        if candidate.weekday() in valid_days and candidate > now_local:
            return candidate

    # Fallback (should never happen since valid_days is non-empty)
    return base_date + timedelta(days=1)


def normalize_days(days: list[int] | None) -> list[int]:
    """Validate and deduplicate weekday list (0=Mon..6=Sun)."""
    if not days:
        return []
    return sorted({int(d) for d in days if 0 <= int(d) <= 6})


@dataclass
class NotificationChannel:
    """A reusable notification channel (announce, mobile alarm, TTS, custom action)."""

    id: str
    name: str
    type: str = CHANNEL_TYPE_NOTIFY_ENTITY
    enabled: bool = True
    is_default: bool = True
    show_quick_toggle: bool = False
    icon: str = "mdi:bell-ring"
    config: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.type not in CHANNEL_TYPES:
            raise ValueError(f"Unsupported channel type: {self.type}")
        if self.type == CHANNEL_TYPE_MOBILE_APP and not self.icon:
            self.icon = "mdi:cellphone-sound"

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NotificationChannel:
        """Deserialize from dict."""
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            type=str(data.get("type", CHANNEL_TYPE_NOTIFY_ENTITY)),
            enabled=bool(data.get("enabled", True)),
            is_default=bool(data.get("is_default", True)),
            show_quick_toggle=bool(data.get("show_quick_toggle", False)),
            icon=str(data.get("icon", "mdi:bell-ring")),
            config=dict(data.get("config", {})),
        )


@dataclass
class Section:
    """A logical group of alarms (e.g. 'Sunday Lunch', 'Weekday Morning')."""

    id: str
    name: str
    icon: str = "mdi:alarm"
    color: str = ""
    sort_order: int = 0
    sort_by: str = DEFAULT_SECTION_SORT
    channel_ids: list[str] = field(default_factory=list)
    anchor_alarm_id: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        if self.sort_by not in SECTION_SORT_OPTIONS:
            self.sort_by = DEFAULT_SECTION_SORT

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Section:
        """Deserialize from dict."""
        raw_sort = str(data.get("sort_by", DEFAULT_SECTION_SORT))
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            icon=str(data.get("icon", "mdi:alarm")),
            color=str(data.get("color", "")),
            sort_order=int(data.get("sort_order", 0)),
            sort_by=raw_sort if raw_sort in SECTION_SORT_OPTIONS else DEFAULT_SECTION_SORT,
            channel_ids=[str(c) for c in data.get("channel_ids", [])],
            anchor_alarm_id=(
                str(data["anchor_alarm_id"])
                if data.get("anchor_alarm_id")
                else None
            ),
            notes=str(data.get("notes", "")),
        )


@dataclass
class Alarm:
    """An individual clock alarm inside a section."""

    id: str
    section_id: str
    name: str
    time: str
    enabled: bool = False
    days: list[int] = field(default_factory=list)
    channel_ids: list[str] | None = None
    custom_message: str = ""
    snooze_minutes: int | None = None
    expose_entity: bool = False
    notes: str = ""
    icon: str = ""

    def __post_init__(self) -> None:
        self.time = normalize_time_str(self.time)
        self.days = normalize_days(self.days)
        if self.channel_ids is not None:
            self.channel_ids = [str(c) for c in self.channel_ids]
        if self.snooze_minutes is not None:
            self.snooze_minutes = max(1, int(self.snooze_minutes))

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Alarm:
        """Deserialize from dict."""
        raw_channels = data.get("channel_ids")
        return cls(
            id=str(data["id"]),
            section_id=str(data["section_id"]),
            name=str(data["name"]),
            time=normalize_time_str(str(data["time"])),
            enabled=bool(data.get("enabled", False)),
            days=normalize_days(data.get("days")),
            channel_ids=(
                [str(c) for c in raw_channels]
                if raw_channels is not None
                else None
            ),
            custom_message=str(data.get("custom_message", "")),
            snooze_minutes=(
                int(data["snooze_minutes"])
                if data.get("snooze_minutes") is not None
                else None
            ),
            expose_entity=bool(data.get("expose_entity", False)),
            notes=str(data.get("notes", "")),
            icon=str(data.get("icon", "")),
        )


@dataclass
class QuickTimer:
    """A countdown quick timer."""

    id: str
    label: str
    duration_seconds: int
    remaining_seconds: int
    finishes_at: str | None = None
    paused: bool = False
    channel_ids: list[str] | None = None
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QuickTimer:
        """Deserialize from dict."""
        raw_channels = data.get("channel_ids")
        return cls(
            id=str(data["id"]),
            label=str(data.get("label", "Quick Timer")),
            duration_seconds=max(1, int(data["duration_seconds"])),
            remaining_seconds=max(0, int(data.get("remaining_seconds", data["duration_seconds"]))),
            finishes_at=str(data["finishes_at"]) if data.get("finishes_at") else None,
            paused=bool(data.get("paused", False)),
            channel_ids=(
                [str(c) for c in raw_channels]
                if isinstance(raw_channels, list) and len(raw_channels) > 0
                else None
            ),
            created_at=str(data.get("created_at", "")),
        )


@dataclass
class SnoozedAlarm:
    """A pending snoozed alarm or timer."""

    id: str
    source_kind: str
    source_id: str
    name: str
    section_id: str | None
    section_name: str
    channel_ids: list[str]
    custom_message: str
    snooze_minutes: int
    fires_at: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SnoozedAlarm:
        """Deserialize from dict."""
        return cls(
            id=str(data["id"]),
            source_kind=str(data.get("source_kind", "alarm")),
            source_id=str(data.get("source_id", "")),
            name=str(data["name"]),
            section_id=str(data["section_id"]) if data.get("section_id") else None,
            section_name=str(data.get("section_name", "")),
            channel_ids=[str(c) for c in data.get("channel_ids", [])],
            custom_message=str(data.get("custom_message", "")),
            snooze_minutes=max(1, int(data.get("snooze_minutes", DEFAULT_SNOOZE_MINUTES))),
            fires_at=str(data["fires_at"]),
        )


@dataclass
class RingingAlarm:
    """An actively ringing alarm instance."""

    ring_id: str
    source_kind: str
    source_id: str
    name: str
    section_id: str | None
    section_name: str
    started_at: str
    channel_ids: list[str] = field(default_factory=list)
    notified_mobile_services: list[str] = field(default_factory=list)
    custom_message: str = ""
    snooze_minutes: int = DEFAULT_SNOOZE_MINUTES

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict."""
        return asdict(self)
