"""Tests for the MC Timers & Alarms WebSocket API."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from custom_components.mc_ha_timers import _read_manifest
from custom_components.mc_ha_timers.const import DOMAIN
from custom_components.mc_ha_timers.engine import TimersEngine
from custom_components.mc_ha_timers.storage import TimersStorage
from custom_components.mc_ha_timers.websocket_api import (
    async_register_websocket_commands,
    ws_alarm_create,
    ws_alarm_toggle,
    ws_channel_create,
    ws_channel_delete,
    ws_channel_test,
    ws_channel_toggle,
    ws_channel_update,
    ws_discover_targets,
    ws_get_state,
    ws_section_create,
    ws_section_set_target_time,
    ws_settings_update,
    ws_subscribe,
    ws_timer_start,
)


class FakeWSConnection:
    """Minimal WebSocket connection capturing sent results, errors, and events."""

    def __init__(self, *, is_admin: bool = True) -> None:
        self.user = SimpleNamespace(is_admin=is_admin)
        self.results: dict[int, Any] = {}
        self.errors: dict[int, tuple[str, str]] = {}
        self.messages: list[dict[str, Any]] = []
        self.subscriptions: dict[int, Any] = {}

    def send_result(self, msg_id: int, result: Any = None) -> None:
        self.results[msg_id] = result

    def send_error(self, msg_id: int, code: str, message: str) -> None:
        self.errors[msg_id] = (code, message)

    def send_message(self, message: dict[str, Any]) -> None:
        self.messages.append(message)


async def _call_ws(handler: Any, hass: Any, conn: FakeWSConnection, msg: dict[str, Any]) -> Any:
    schema = handler._ws_schema
    validated = schema(msg)
    res = handler(hass, conn, validated)
    if hasattr(res, "__await__"):
        await res
    msg_id = msg["id"]
    assert msg_id not in conn.errors, f"Unexpected WS error: {conn.errors[msg_id]}"
    return conn.results[msg_id]


async def _call_ws_expect_error(
    handler: Any, hass: Any, conn: FakeWSConnection, msg: dict[str, Any]
) -> tuple[str, str]:
    schema = handler._ws_schema
    validated = schema(msg)
    res = handler(hass, conn, validated)
    if hasattr(res, "__await__"):
        await res
    msg_id = msg["id"]
    assert msg_id not in conn.results, f"Expected WS error, got result: {conn.results[msg_id]}"
    assert msg_id in conn.errors
    return conn.errors[msg_id]


async def test_websocket_registration_and_crud(fake_hass) -> None:
    storage = TimersStorage(fake_hass)
    await storage.async_load()
    manifest = _read_manifest()
    engine = TimersEngine(
        fake_hass,
        storage,
        about_info={
            "name": manifest["name"],
            "version": manifest["version"],
            "documentation": manifest["documentation"],
            "issue_tracker": manifest["issue_tracker"],
        },
    )
    await engine.async_start()
    fake_hass.data.setdefault(DOMAIN, {})["engine"] = engine

    async_register_websocket_commands(fake_hass)
    assert len(fake_hass._ws_commands) == 31

    conn = FakeWSConnection()

    # Subscribe to live pushes
    sub_state = await _call_ws(
        ws_subscribe, fake_hass, conn, {"id": 1, "type": f"{DOMAIN}/subscribe"}
    )
    assert sub_state["sections"] == []
    assert 1 in conn.subscriptions

    # Create section via WS -> triggers live push event to subscriber
    sec = await _call_ws(
        ws_section_create,
        fake_hass,
        conn,
        {"id": 2, "type": f"{DOMAIN}/section/create", "name": "Morning Routine"},
    )
    assert sec["name"] == "Morning Routine"
    assert len(conn.messages) >= 1

    # Create alarm & toggle via WS
    alm = await _call_ws(
        ws_alarm_create,
        fake_hass,
        conn,
        {
            "id": 3,
            "type": f"{DOMAIN}/alarm/create",
            "section_id": sec["id"],
            "name": "Leave House",
            "time": "08:30",
            "enabled": False,
        },
    )
    toggled = await _call_ws(
        ws_alarm_toggle,
        fake_hass,
        conn,
        {"id": 4, "type": f"{DOMAIN}/alarm/toggle", "alarm_id": alm["id"], "enabled": True},
    )
    assert toggled["enabled"] is True

    # Set target time via WS
    shift_res = await _call_ws(
        ws_section_set_target_time,
        fake_hass,
        conn,
        {
            "id": 5,
            "type": f"{DOMAIN}/section/set_target_time",
            "section_id": sec["id"],
            "target_time": "09:00",
        },
    )
    assert shift_res["delta_minutes"] == 30

    # Create notification channel via WS
    ch = await _call_ws(
        ws_channel_create,
        fake_hass,
        conn,
        {
            "id": 6,
            "type": f"{DOMAIN}/channel/create",
            "name": "Primary Phone",
            "channel_type": "mobile_app",
            "show_quick_toggle": True,
            "config": {"service": "mobile_app_phone_1", "repeating": True},
        },
    )
    assert ch["name"] == "Primary Phone"

    # Start quick timer via WS with explicit channel_ids
    qt = await _call_ws(
        ws_timer_start,
        fake_hass,
        conn,
        {
            "id": 7,
            "type": f"{DOMAIN}/timer/start",
            "duration_seconds": 300,
            "label": "break timer",
            "channel_ids": [ch["id"]],
        },
    )
    assert qt["label"] == "Break Timer"
    assert qt["channel_ids"] == [ch["id"]]

    # Update settings via WS
    updated_settings = await _call_ws(
        ws_settings_update,
        fake_hass,
        conn,
        {"id": 8, "type": f"{DOMAIN}/settings/update", "time_format": "24h", "default_snooze_minutes": 10},
    )
    assert updated_settings["time_format"] == "24h"
    assert updated_settings["default_snooze_minutes"] == 10

    # Discover targets (excludes notify.everywhere_announce)
    fake_hass.states.async_set("notify.everywhere_announce", "unknown", {"friendly_name": "Everywhere"})
    fake_hass.states.async_set("notify.kitchen_echo_announce", "unknown", {"friendly_name": "Kitchen Echo Announce"})
    fake_hass.services.async_register("notify", "mobile_app_phone_1", lambda c: None)
    fake_hass.states.async_set("input_datetime.morning_wake_up", "07:00:00", {"friendly_name": "Morning Wake Up"})
    discovered = await _call_ws(
        ws_discover_targets,
        fake_hass,
        conn,
        {"id": 9, "type": f"{DOMAIN}/discover_targets"},
    )
    assert "mobile_app_phone_1" in discovered["mobile_services"]
    assert not any(e["entity_id"] == "notify.everywhere_announce" for e in discovered["notify_entities"])
    assert any(e["entity_id"] == "notify.kitchen_echo_announce" for e in discovered["notify_entities"])

    # Fetch full state (includes version synced from manifest.json)
    full = await _call_ws(ws_get_state, fake_hass, conn, {"id": 10, "type": f"{DOMAIN}/get_state"})
    assert len(full["sections"]) == 1
    assert len(full["alarms"]) == 1
    assert full["alarms"][0]["time"] == "09:00"
    assert len(full["quick_timers"]) == 1
    assert full["about"]["version"] == manifest["version"]
    assert Path("custom_components/mc_ha_timers/manifest.json").exists()

    conn.subscriptions[1]()
    await engine.async_stop()


async def test_channel_mutations_require_admin(fake_hass) -> None:
    """Channel create, update, and delete require admin; non-admins can still use existing channels."""
    for handler in (ws_channel_create, ws_channel_update, ws_channel_delete):
        assert getattr(handler, "_ws_require_admin", False) is True
        assert getattr(handler, "_ws_decorators", []) == [
            "async_response",
            "require_admin",
            "websocket_command",
        ]

    storage = TimersStorage(fake_hass)
    await storage.async_load()
    engine = TimersEngine(fake_hass, storage)
    await engine.async_start()
    fake_hass.data.setdefault(DOMAIN, {})["engine"] = engine

    admin_conn = FakeWSConnection(is_admin=True)
    user_conn = FakeWSConnection(is_admin=False)

    # Non-admin cannot create a custom_action channel
    code, _ = await _call_ws_expect_error(
        ws_channel_create,
        fake_hass,
        user_conn,
        {
            "id": 1,
            "type": f"{DOMAIN}/channel/create",
            "name": "Restart HA",
            "channel_type": "custom_action",
            "config": {"service": "homeassistant.restart", "data": {}},
        },
    )
    assert code == "unauthorized"
    assert storage.channels == {}

    # Admin can create a channel
    ch = await _call_ws(
        ws_channel_create,
        fake_hass,
        admin_conn,
        {
            "id": 2,
            "type": f"{DOMAIN}/channel/create",
            "name": "Kitchen Speaker",
            "channel_type": "notify_entity",
            "config": {"entity_ids": ["notify.kitchen_echo_announce"]},
        },
    )
    assert ch["id"] in storage.channels

    # Non-admin cannot update or delete the admin's channel
    code, _ = await _call_ws_expect_error(
        ws_channel_update,
        fake_hass,
        user_conn,
        {
            "id": 3,
            "type": f"{DOMAIN}/channel/update",
            "channel_id": ch["id"],
            "channel_type": "custom_action",
            "config": {"service": "homeassistant.restart", "data": {}},
        },
    )
    assert code == "unauthorized"
    assert storage.channels[ch["id"]].type == "notify_entity"

    code, _ = await _call_ws_expect_error(
        ws_channel_delete,
        fake_hass,
        user_conn,
        {
            "id": 4,
            "type": f"{DOMAIN}/channel/delete",
            "channel_id": ch["id"],
        },
    )
    assert code == "unauthorized"
    assert ch["id"] in storage.channels

    # Non-admin can still toggle/test existing channels and manage alarms/timers
    toggled = await _call_ws(
        ws_channel_toggle,
        fake_hass,
        user_conn,
        {
            "id": 5,
            "type": f"{DOMAIN}/channel/toggle",
            "channel_id": ch["id"],
            "enabled": False,
        },
    )
    assert toggled["enabled"] is False

    tested = await _call_ws(
        ws_channel_test,
        fake_hass,
        user_conn,
        {"id": 6, "type": f"{DOMAIN}/channel/test", "channel_id": ch["id"]},
    )
    assert tested == {"ok": True}

    sec = await _call_ws(
        ws_section_create,
        fake_hass,
        user_conn,
        {"id": 7, "type": f"{DOMAIN}/section/create", "name": "Daily"},
    )
    alm = await _call_ws(
        ws_alarm_create,
        fake_hass,
        user_conn,
        {
            "id": 8,
            "type": f"{DOMAIN}/alarm/create",
            "section_id": sec["id"],
            "name": "Wake Up",
            "time": "07:00",
            "channel_ids": [ch["id"]],
        },
    )
    assert alm["channel_ids"] == [ch["id"]]

    qt = await _call_ws(
        ws_timer_start,
        fake_hass,
        user_conn,
        {
            "id": 9,
            "type": f"{DOMAIN}/timer/start",
            "duration_seconds": 120,
            "label": "Tea",
            "channel_ids": [ch["id"]],
        },
    )
    assert qt["channel_ids"] == [ch["id"]]

    # Admin can update and delete the channel
    updated = await _call_ws(
        ws_channel_update,
        fake_hass,
        admin_conn,
        {
            "id": 10,
            "type": f"{DOMAIN}/channel/update",
            "channel_id": ch["id"],
            "name": "Kitchen Echo",
        },
    )
    assert updated["name"] == "Kitchen Echo"

    deleted = await _call_ws(
        ws_channel_delete,
        fake_hass,
        admin_conn,
        {"id": 11, "type": f"{DOMAIN}/channel/delete", "channel_id": ch["id"]},
    )
    assert deleted == {"ok": True}
    assert ch["id"] not in storage.channels

    await engine.async_stop()
