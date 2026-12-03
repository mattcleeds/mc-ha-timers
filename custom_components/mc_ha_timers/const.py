"""Constants for MC Timers & Alarms."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "mc_ha_timers"
INTEGRATION_NAME = "MC Timers & Alarms"

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.BUTTON,
]

# Storage
STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}.storage"

# Frontend / Sidebar Panel
FRONTEND_URL_PATH = "mc-timers"
FRONTEND_STATIC_URL = f"/{DOMAIN}_panel"
FRONTEND_PANEL_FILENAME = "mc-timers-panel.js"
FRONTEND_WEBCOMPONENT_NAME = "mc-timers-panel"

# Config / Options keys
CONF_SIDEBAR_TITLE = "sidebar_title"
CONF_SIDEBAR_ICON = "sidebar_icon"
CONF_REQUIRE_ADMIN = "require_admin"
CONF_DEFAULT_SNOOZE_MINUTES = "default_snooze_minutes"
CONF_TIME_FORMAT = "time_format"

DEFAULT_SIDEBAR_TITLE = "Alarms"
DEFAULT_SIDEBAR_ICON = "mdi:alarm-multiple"
DEFAULT_REQUIRE_ADMIN = False
DEFAULT_SNOOZE_MINUTES = 5
DEFAULT_TIME_FORMAT = "12h"  # "12h" or "24h"

# Section alarm sort options
SECTION_SORT_TIME_ASC = "time_asc"
SECTION_SORT_TIME_DESC = "time_desc"
SECTION_SORT_NAME_ASC = "name_asc"
SECTION_SORT_NAME_DESC = "name_desc"
SECTION_SORT_OPTIONS = (
    SECTION_SORT_TIME_ASC,
    SECTION_SORT_TIME_DESC,
    SECTION_SORT_NAME_ASC,
    SECTION_SORT_NAME_DESC,
)
DEFAULT_SECTION_SORT = SECTION_SORT_TIME_ASC

# Notification channel types
CHANNEL_TYPE_NOTIFY_ENTITY = "notify_entity"
CHANNEL_TYPE_MOBILE_APP = "mobile_app"
CHANNEL_TYPE_TTS = "tts"
CHANNEL_TYPE_CUSTOM_ACTION = "custom_action"

CHANNEL_TYPES = (
    CHANNEL_TYPE_NOTIFY_ENTITY,
    CHANNEL_TYPE_MOBILE_APP,
    CHANNEL_TYPE_TTS,
    CHANNEL_TYPE_CUSTOM_ACTION,
)

# Group notify entities that should never be used directly (use individual devices instead)
EXCLUDED_NOTIFY_ENTITIES = frozenset({"notify.everywhere_announce"})

# Mobile notification action prefixes
ACTION_PREFIX_STOP = "MC_TIMER_STOP_"
ACTION_PREFIX_SNOOZE = "MC_TIMER_SNOOZE_"

# Events
EVENT_ALARM_TRIGGERED = f"{DOMAIN}_alarm_triggered"
EVENT_ALARM_STOPPED = f"{DOMAIN}_alarm_stopped"
EVENT_ALARM_SNOOZED = f"{DOMAIN}_alarm_snoozed"
EVENT_DATA_UPDATED = f"{DOMAIN}_data_updated"

# Dispatcher signals
SIGNAL_STATE_UPDATED = f"{DOMAIN}_state_updated"
SIGNAL_SECTIONS_UPDATED = f"{DOMAIN}_sections_updated"
SIGNAL_SWITCHES_UPDATED = f"{DOMAIN}_switches_updated"

# Default quick timer presets (seconds)
DEFAULT_QUICK_TIMER_PRESETS: list[int] = [60, 180, 300, 600, 900, 1200, 1800, 2700, 3600]
