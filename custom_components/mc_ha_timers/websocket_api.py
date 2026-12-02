"""WebSocket API for the MC Timers & Alarms sidebar panel."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import (
    CHANNEL_TYPES,
    DEFAULT_SECTION_SORT,
    DOMAIN,
    EXCLUDED_NOTIFY_ENTITIES,
    SECTION_SORT_OPTIONS,
)
from .engine import TimersEngine


def _get_engine(hass: HomeAssistant) -> TimersEngine | None:
    """Fetch active TimersEngine instance."""
    domain_data = hass.data.get(DOMAIN)
    if not isinstance(domain_data, dict):
        return None
    return domain_data.get("engine")


@callback
def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register all WebSocket commands for MC Timers & Alarms."""
    commands = [
        ws_subscribe,
        ws_get_state,
        ws_discover_targets,
        ws_section_create,
        ws_section_update,
        ws_section_delete,
        ws_section_arm_all,
        ws_section_disarm_all,
        ws_section_shift,
        ws_section_set_target_time,
        ws_section_reorder,
        ws_alarm_create,
        ws_alarm_update,
        ws_alarm_delete,
        ws_alarm_toggle,
        ws_alarm_test,
        ws_channel_create,
        ws_channel_update,
        ws_channel_delete,
        ws_channel_toggle,
        ws_channel_test,
        ws_timer_start,
        ws_timer_pause,
        ws_timer_resume,
        ws_timer_adjust,
        ws_timer_cancel,
        ws_ringing_stop,
        ws_ringing_snooze,
        ws_snooze_cancel,
        ws_settings_update,
        ws_import_legacy_sunday_lunch,
        ws_import_input_datetimes,
    ]
    for cmd in commands:
        websocket_api.async_register_command(hass, cmd)


# ------------------------------------------------------------------
# Subscription, State & Discovery
# ------------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Subscribe to live state pushes for the panel."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "MC Timers engine not loaded")
        return

    msg_id = msg["id"]

    @callback
    def _push_update() -> None:
        connection.send_message(
            websocket_api.event_message(msg_id, engine.get_full_state())
        )

    unsub = engine.add_ws_listener(_push_update)
    connection.subscriptions[msg_id] = unsub
    connection.send_result(msg_id, engine.get_full_state())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get_state"})
@callback
def ws_get_state(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return full state snapshot."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "MC Timers engine not loaded")
        return
    connection.send_result(msg["id"], engine.get_full_state())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/discover_targets"})
@callback
def ws_discover_targets(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Discover HA notification targets, TTS, media players, and input_datetime helpers."""
    notify_entities = sorted(
        [
            {
                "entity_id": st.entity_id,
                "name": st.attributes.get("friendly_name", st.entity_id),
                "state": st.state,
                "is_announce": st.entity_id.endswith("_announce"),
            }
            for st in hass.states.async_all("notify")
            if st.entity_id not in EXCLUDED_NOTIFY_ENTITIES
        ],
        key=lambda x: (not x["is_announce"], x["name"].lower()),
    )

    notify_services = sorted(
        [
            srv
            for srv in hass.services.async_services().get("notify", {}).keys()
            if srv != "send_message"
        ]
    )
    mobile_services = [s for s in notify_services if s.startswith("mobile_app_")]

    tts_entities = sorted(
        [
            {
                "entity_id": st.entity_id,
                "name": st.attributes.get("friendly_name", st.entity_id),
            }
            for st in hass.states.async_all("tts")
        ],
        key=lambda x: x["name"].lower(),
    )

    media_players = sorted(
        [
            {
                "entity_id": st.entity_id,
                "name": st.attributes.get("friendly_name", st.entity_id),
            }
            for st in hass.states.async_all("media_player")
        ],
        key=lambda x: x["name"].lower(),
    )

    input_datetimes = sorted(
        [
            {
                "entity_id": st.entity_id,
                "name": st.attributes.get("friendly_name", st.entity_id),
                "state": st.state,
                "has_matching_boolean": (
                    hass.states.get(f"input_boolean.{st.object_id}") is not None
                ),
            }
            for st in hass.states.async_all("input_datetime")
        ],
        key=lambda x: x["name"].lower(),
    )

    has_legacy_sunday_lunch = any(
        hass.states.get(f"input_datetime.{slug}") is not None
        for slug in ("switch_oven_on", "meat_in", "gravy_and_serve")
    )

    connection.send_result(
        msg["id"],
        {
            "notify_entities": notify_entities,
            "mobile_services": mobile_services,
            "all_notify_services": notify_services,
            "tts_entities": tts_entities,
            "media_players": media_players,
            "input_datetimes": input_datetimes,
            "has_legacy_sunday_lunch": has_legacy_sunday_lunch,
        },
    )


# ------------------------------------------------------------------
# Sections
# ------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/section/create",
        vol.Required("name"): str,
        vol.Optional("icon", default="mdi:alarm"): str,
        vol.Optional("color", default=""): str,
        vol.Optional("channel_ids", default=[]): [str],
        vol.Optional("notes", default=""): str,
        vol.Optional("sort_by", default=DEFAULT_SECTION_SORT): vol.In(SECTION_SORT_OPTIONS),
    }
)
@websocket_api.async_response
async def ws_section_create(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Create a new section."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        sec = await engine.storage.async_create_section(
            name=msg["name"],
            icon=msg["icon"],
            color=msg["color"],
            channel_ids=msg["channel_ids"],
            notes=msg["notes"],
            sort_by=msg["sort_by"],
        )
        engine.notify_update(sections_changed=True)
        connection.send_result(msg["id"], sec.to_dict())
    except (ValueError, KeyError) as err:
        connection.send_error(msg["id"], "invalid_input", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/section/update",
        vol.Required("section_id"): str,
        vol.Optional("name"): str,
        vol.Optional("icon"): str,
        vol.Optional("color"): str,
        vol.Optional("channel_ids"): [str],
        vol.Optional("anchor_alarm_id"): vol.Any(str, None),
        vol.Optional("notes"): str,
        vol.Optional("sort_by"): vol.In(SECTION_SORT_OPTIONS),
    }
)
@websocket_api.async_response
async def ws_section_update(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Update an existing section."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    updates = {
        k: msg[k]
        for k in ("name", "icon", "color", "channel_ids", "anchor_alarm_id", "notes", "sort_by")
        if k in msg
    }
    try:
        sec = await engine.storage.async_update_section(msg["section_id"], **updates)
        engine.notify_update(sections_changed=True)
        connection.send_result(msg["id"], sec.to_dict())
    except (ValueError, KeyError) as err:
        connection.send_error(msg["id"], "invalid_input", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/section/delete",
        vol.Required("section_id"): str,
    }
)
@websocket_api.async_response
async def ws_section_delete(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a section and its alarms."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        deleted_alarms = await engine.storage.async_delete_section(msg["section_id"])
        engine.notify_update(sections_changed=True, switches_changed=True)
        connection.send_result(msg["id"], {"deleted_alarms": deleted_alarms})
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/section/arm_all",
        vol.Required("section_id"): str,
    }
)
@websocket_api.async_response
async def ws_section_arm_all(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Arm every alarm in a section."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        count = await engine.storage.async_set_section_armed(msg["section_id"], True)
        engine.notify_update()
        connection.send_result(msg["id"], {"count": count})
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/section/disarm_all",
        vol.Required("section_id"): str,
    }
)
@websocket_api.async_response
async def ws_section_disarm_all(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Disarm every alarm in a section."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        count = await engine.storage.async_set_section_armed(msg["section_id"], False)
        engine.notify_update()
        connection.send_result(msg["id"], {"count": count})
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/section/shift",
        vol.Required("section_id"): str,
        vol.Required("delta_minutes"): int,
    }
)
@websocket_api.async_response
async def ws_section_shift(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Shift all alarms in a section by delta_minutes."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        count = await engine.storage.async_shift_section(
            msg["section_id"], msg["delta_minutes"]
        )
        engine.notify_update()
        connection.send_result(msg["id"], {"shifted_count": count})
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/section/set_target_time",
        vol.Required("section_id"): str,
        vol.Required("target_time"): str,
        vol.Optional("anchor_alarm_id"): vol.Any(str, None),
    }
)
@websocket_api.async_response
async def ws_section_set_target_time(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Shift all alarms in a section so the anchor alarm hits target_time."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        result = await engine.storage.async_set_section_target_time(
            section_id=msg["section_id"],
            target_time=msg["target_time"],
            anchor_alarm_id=msg.get("anchor_alarm_id"),
        )
        engine.notify_update()
        connection.send_result(msg["id"], result)
    except (ValueError, KeyError) as err:
        connection.send_error(msg["id"], "invalid_input", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/section/reorder",
        vol.Required("section_ids"): [str],
    }
)
@websocket_api.async_response
async def ws_section_reorder(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Reorder sections."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    await engine.storage.async_reorder_sections(msg["section_ids"])
    engine.notify_update()
    connection.send_result(msg["id"], {"ok": True})


# ------------------------------------------------------------------
# Alarms
# ------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/alarm/create",
        vol.Required("section_id"): str,
        vol.Required("name"): str,
        vol.Required("time"): str,
        vol.Optional("enabled", default=False): bool,
        vol.Optional("days", default=[]): [int],
        vol.Optional("channel_ids", default=None): vol.Any([str], None),
        vol.Optional("custom_message", default=""): str,
        vol.Optional("snooze_minutes", default=None): vol.Any(int, None),
        vol.Optional("expose_entity", default=False): bool,
        vol.Optional("notes", default=""): str,
        vol.Optional("icon", default=""): str,
    }
)
@websocket_api.async_response
async def ws_alarm_create(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Create a new alarm."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        alarm = await engine.storage.async_create_alarm(
            section_id=msg["section_id"],
            name=msg["name"],
            time=msg["time"],
            enabled=msg["enabled"],
            days=msg["days"],
            channel_ids=msg["channel_ids"],
            custom_message=msg["custom_message"],
            snooze_minutes=msg["snooze_minutes"],
            expose_entity=msg["expose_entity"],
            notes=msg["notes"],
            icon=msg["icon"],
        )
        engine.notify_update(switches_changed=alarm.expose_entity)
        connection.send_result(msg["id"], alarm.to_dict())
    except (ValueError, KeyError) as err:
        connection.send_error(msg["id"], "invalid_input", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/alarm/update",
        vol.Required("alarm_id"): str,
        vol.Optional("section_id"): str,
        vol.Optional("name"): str,
        vol.Optional("time"): str,
        vol.Optional("enabled"): bool,
        vol.Optional("days"): [int],
        vol.Optional("channel_ids"): vol.Any([str], None),
        vol.Optional("custom_message"): str,
        vol.Optional("snooze_minutes"): vol.Any(int, None),
        vol.Optional("expose_entity"): bool,
        vol.Optional("notes"): str,
        vol.Optional("icon"): str,
    }
)
@websocket_api.async_response
async def ws_alarm_update(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Update an existing alarm."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    updates = {
        k: msg[k]
        for k in (
            "section_id",
            "name",
            "time",
            "enabled",
            "days",
            "channel_ids",
            "custom_message",
            "snooze_minutes",
            "expose_entity",
            "notes",
            "icon",
        )
        if k in msg
    }
    try:
        old = engine.storage.alarms.get(msg["alarm_id"])
        was_exposed = old.expose_entity if old else False
        alarm = await engine.storage.async_update_alarm(msg["alarm_id"], **updates)
        switches_changed = was_exposed != alarm.expose_entity or (
            alarm.expose_entity and ("name" in updates or "icon" in updates)
        )
        engine.notify_update(switches_changed=switches_changed)
        connection.send_result(msg["id"], alarm.to_dict())
    except (ValueError, KeyError) as err:
        connection.send_error(msg["id"], "invalid_input", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/alarm/delete",
        vol.Required("alarm_id"): str,
    }
)
@websocket_api.async_response
async def ws_alarm_delete(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete an alarm."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        old = engine.storage.alarms.get(msg["alarm_id"])
        was_exposed = old.expose_entity if old else False
        await engine.storage.async_delete_alarm(msg["alarm_id"])
        engine.notify_update(switches_changed=was_exposed)
        connection.send_result(msg["id"], {"ok": True})
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/alarm/toggle",
        vol.Required("alarm_id"): str,
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
async def ws_alarm_toggle(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Arm or disarm a single alarm."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        alarm = await engine.storage.async_set_alarm_enabled(
            msg["alarm_id"], msg["enabled"]
        )
        engine.notify_update()
        connection.send_result(msg["id"], alarm.to_dict())
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/alarm/test",
        vol.Required("alarm_id"): str,
    }
)
@websocket_api.async_response
async def ws_alarm_test(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Fire an alarm immediately for testing."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        await engine.async_test_alarm(msg["alarm_id"])
        connection.send_result(msg["id"], {"ok": True})
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


# ------------------------------------------------------------------
# Notification Channels
# ------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/channel/create",
        vol.Required("name"): str,
        vol.Required("channel_type"): vol.In(CHANNEL_TYPES),
        vol.Required("config"): dict,
        vol.Optional("enabled", default=True): bool,
        vol.Optional("is_default", default=True): bool,
        vol.Optional("show_quick_toggle", default=False): bool,
        vol.Optional("icon", default="mdi:bell-ring"): str,
    }
)
@websocket_api.async_response
async def ws_channel_create(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Create a notification channel."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        ch = await engine.storage.async_create_channel(
            name=msg["name"],
            channel_type=msg["channel_type"],
            config=msg["config"],
            enabled=msg["enabled"],
            is_default=msg["is_default"],
            show_quick_toggle=msg["show_quick_toggle"],
            icon=msg["icon"],
        )
        engine.notify_update(switches_changed=ch.show_quick_toggle)
        connection.send_result(msg["id"], ch.to_dict())
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_input", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/channel/update",
        vol.Required("channel_id"): str,
        vol.Optional("name"): str,
        vol.Optional("channel_type"): vol.In(CHANNEL_TYPES),
        vol.Optional("config"): dict,
        vol.Optional("enabled"): bool,
        vol.Optional("is_default"): bool,
        vol.Optional("show_quick_toggle"): bool,
        vol.Optional("icon"): str,
    }
)
@websocket_api.async_response
async def ws_channel_update(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Update a notification channel."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    updates: dict[str, Any] = {}
    for k in ("name", "config", "enabled", "is_default", "show_quick_toggle", "icon"):
        if k in msg:
            updates[k] = msg[k]
    if "channel_type" in msg:
        updates["type"] = msg["channel_type"]
    try:
        ch = await engine.storage.async_update_channel(msg["channel_id"], **updates)
        engine.notify_update(switches_changed=True)
        connection.send_result(msg["id"], ch.to_dict())
    except (ValueError, KeyError) as err:
        connection.send_error(msg["id"], "invalid_input", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/channel/delete",
        vol.Required("channel_id"): str,
    }
)
@websocket_api.async_response
async def ws_channel_delete(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a notification channel."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        await engine.storage.async_delete_channel(msg["channel_id"])
        engine.notify_update(switches_changed=True)
        connection.send_result(msg["id"], {"ok": True})
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/channel/toggle",
        vol.Required("channel_id"): str,
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
async def ws_channel_toggle(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Toggle a notification channel on/off."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        ch = await engine.storage.async_update_channel(
            msg["channel_id"], enabled=msg["enabled"]
        )
        engine.notify_update()
        connection.send_result(msg["id"], ch.to_dict())
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/channel/test",
        vol.Required("channel_id"): str,
    }
)
@websocket_api.async_response
async def ws_channel_test(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send a test notification to a channel."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        await engine.async_test_channel(msg["channel_id"])
        connection.send_result(msg["id"], {"ok": True})
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


# ------------------------------------------------------------------
# Quick Timers
# ------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/timer/start",
        vol.Required("duration_seconds"): int,
        vol.Optional("label", default=""): str,
        vol.Optional("channel_ids", default=None): vol.Any([str], None),
    }
)
@websocket_api.async_response
async def ws_timer_start(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Start a quick countdown timer."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    qt = await engine.async_start_quick_timer(
        duration_seconds=msg["duration_seconds"],
        label=msg["label"],
        channel_ids=msg["channel_ids"],
    )
    connection.send_result(msg["id"], qt.to_dict())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/timer/pause",
        vol.Required("timer_id"): str,
    }
)
@websocket_api.async_response
async def ws_timer_pause(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Pause a running quick timer."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        qt = await engine.async_pause_quick_timer(msg["timer_id"])
        connection.send_result(msg["id"], qt.to_dict())
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/timer/resume",
        vol.Required("timer_id"): str,
    }
)
@websocket_api.async_response
async def ws_timer_resume(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Resume a paused quick timer."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        qt = await engine.async_resume_quick_timer(msg["timer_id"])
        connection.send_result(msg["id"], qt.to_dict())
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/timer/adjust",
        vol.Required("timer_id"): str,
        vol.Required("delta_seconds"): int,
    }
)
@websocket_api.async_response
async def ws_timer_adjust(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Add or subtract seconds from a quick timer."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        qt = await engine.async_adjust_quick_timer(
            msg["timer_id"], msg["delta_seconds"]
        )
        connection.send_result(msg["id"], qt.to_dict())
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/timer/cancel",
        vol.Required("timer_id"): str,
    }
)
@websocket_api.async_response
async def ws_timer_cancel(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Cancel a quick timer."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    await engine.async_cancel_quick_timer(msg["timer_id"])
    connection.send_result(msg["id"], {"ok": True})


# ------------------------------------------------------------------
# Ringing & Snoozing
# ------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/ringing/stop",
        vol.Optional("ring_id", default=None): vol.Any(str, None),
    }
)
@websocket_api.async_response
async def ws_ringing_stop(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Stop one or all ringing alarms."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    stopped = await engine.async_stop_ringing(msg["ring_id"])
    connection.send_result(msg["id"], {"stopped": stopped})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/ringing/snooze",
        vol.Optional("ring_id", default=None): vol.Any(str, None),
        vol.Optional("minutes", default=None): vol.Any(int, None),
    }
)
@websocket_api.async_response
async def ws_ringing_snooze(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Snooze one or all ringing alarms."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    created = await engine.async_snooze_ringing(msg["ring_id"], msg["minutes"])
    connection.send_result(msg["id"], {"snoozed": [s.to_dict() for s in created]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/snooze/cancel",
        vol.Required("snooze_id"): str,
    }
)
@websocket_api.async_response
async def ws_snooze_cancel(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Cancel a pending snoozed alarm."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    await engine.async_cancel_snoozed_alarm(msg["snooze_id"])
    connection.send_result(msg["id"], {"ok": True})


# ------------------------------------------------------------------
# Settings & Importers
# ------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/settings/update",
        vol.Optional("time_format"): vol.In(["12h", "24h"]),
        vol.Optional("default_snooze_minutes"): int,
        vol.Optional("include_quick_timers_in_next_alarm"): bool,
        vol.Optional("quick_timer_presets"): [int],
    }
)
@websocket_api.async_response
async def ws_settings_update(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Update global runtime settings."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    updates = {
        k: msg[k]
        for k in (
            "time_format",
            "default_snooze_minutes",
            "include_quick_timers_in_next_alarm",
            "quick_timer_presets",
        )
        if k in msg
    }
    settings = await engine.storage.async_update_settings(**updates)
    engine.notify_update()
    connection.send_result(msg["id"], settings)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/import/legacy_sunday_lunch"}
)
@websocket_api.async_response
async def ws_import_legacy_sunday_lunch(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """One-click migration of existing Sunday Lunch helpers & notification channels."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    result = await engine.storage.async_import_legacy_sunday_lunch()
    engine.notify_update(sections_changed=True, switches_changed=True)
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/import/input_datetimes",
        vol.Required("section_id"): str,
        vol.Required("entity_ids"): [str],
    }
)
@websocket_api.async_response
async def ws_import_input_datetimes(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Import selected HA input_datetime.* helpers into a section."""
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_ready", "Engine not loaded")
        return
    try:
        count = await engine.storage.async_import_input_datetimes(
            msg["section_id"], msg["entity_ids"]
        )
        engine.notify_update()
        connection.send_result(msg["id"], {"imported_count": count})
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))
