"""End-to-end tests for storage, alarm engine, notifications, quick timers, entities, and services."""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from homeassistant.config_entries import ConfigEntry
from homeassistant.util import dt as dt_util

from custom_components.mc_ha_timers.binary_sensor import RingingBinarySensor
from custom_components.mc_ha_timers.button import SnoozeAlarmButton, StopAlarmButton
from custom_components.mc_ha_timers.const import (
    ACTION_PREFIX_SNOOZE,
    ACTION_PREFIX_STOP,
    CHANNEL_TYPE_CUSTOM_ACTION,
    CHANNEL_TYPE_MOBILE_APP,
    CHANNEL_TYPE_NOTIFY_ENTITY,
    CHANNEL_TYPE_TTS,
    DOMAIN,
    EVENT_ALARM_SNOOZED,
    EVENT_ALARM_STOPPED,
    EVENT_ALARM_TRIGGERED,
)
from custom_components.mc_ha_timers.engine import TimersEngine
from custom_components.mc_ha_timers.sensor import (
    ActiveAlarmsCountSensor,
    GlobalNextAlarmSensor,
    NextQuickTimerSensor,
    SectionNextAlarmSensor,
)
from custom_components.mc_ha_timers.services import async_register_services
from custom_components.mc_ha_timers.storage import TimersStorage
from custom_components.mc_ha_timers.switch import AlarmExposedSwitch, ChannelToggleSwitch

LONDON = ZoneInfo("Europe/London")


async def _make_engine(fake_hass) -> TimersEngine:
    storage = TimersStorage(fake_hass)
    await storage.async_load()
    engine = TimersEngine(fake_hass, storage)
    await engine.async_start()
    fake_hass.data.setdefault(DOMAIN, {})["engine"] = engine
    return engine


async def test_title_case_on_create_and_update(fake_hass) -> None:
    engine = await _make_engine(fake_hass)
    sec = await engine.storage.async_create_section("weekday morning")
    assert sec.name == "Weekday Morning"

    updated_sec = await engine.storage.async_update_section(sec.id, name="chef's morning routine")
    assert updated_sec.name == "Chef's Morning Routine"

    alm = await engine.storage.async_create_alarm(
        sec.id,
        "switch oven on / prep meat",
        "11:00",
        custom_message="time to preheat the oven for {section}",
    )
    assert alm.name == "Switch Oven On / Prep Meat"
    assert alm.custom_message == "Time To Preheat The Oven For {section}"

    updated_alm = await engine.storage.async_update_alarm(
        alm.id,
        name="gravy & serve",
        custom_message="dinner is served!",
    )
    assert updated_alm.name == "Gravy & Serve"
    assert updated_alm.custom_message == "Dinner Is Served!"
    await engine.async_stop()


async def test_section_sort_options(fake_hass) -> None:
    engine = await _make_engine(fake_hass)
    sec = await engine.storage.async_create_section("Kitchen")
    assert sec.sort_by == "time_asc"

    await engine.storage.async_create_alarm(sec.id, "Zebra", "11:00")
    await engine.storage.async_create_alarm(sec.id, "Apple", "13:00")
    await engine.storage.async_create_alarm(sec.id, "Mango", "12:00")

    assert [a.name for a in engine.storage.get_section_alarms(sec.id)] == [
        "Zebra",
        "Mango",
        "Apple",
    ]

    await engine.storage.async_update_section(sec.id, sort_by="time_desc")
    assert [a.name for a in engine.storage.get_section_alarms(sec.id)] == [
        "Apple",
        "Mango",
        "Zebra",
    ]

    await engine.storage.async_update_section(sec.id, sort_by="name_asc")
    assert [a.name for a in engine.storage.get_section_alarms(sec.id)] == [
        "Apple",
        "Mango",
        "Zebra",
    ]

    await engine.storage.async_update_section(sec.id, sort_by="name_desc")
    assert [a.name for a in engine.storage.get_section_alarms(sec.id)] == [
        "Zebra",
        "Mango",
        "Apple",
    ]

    # Persistence reload preserves sort_by
    reloaded = TimersStorage(fake_hass)
    await reloaded.async_load()
    assert reloaded.sections[sec.id].sort_by == "name_desc"
    await engine.async_stop()


async def test_section_shift_and_target_time(fake_hass) -> None:
    engine = await _make_engine(fake_hass)
    sec = await engine.storage.async_create_section("Sunday Lunch", icon="mdi:silverware-fork-knife")
    a1 = await engine.storage.async_create_alarm(sec.id, "Switch Oven On", "11:00", enabled=True)
    a2 = await engine.storage.async_create_alarm(sec.id, "Meat In", "11:30", enabled=True)
    a3 = await engine.storage.async_create_alarm(sec.id, "Gravy and Serve", "13:30", enabled=True)
    await engine.storage.async_update_section(sec.id, anchor_alarm_id=a3.id)

    # Shift entire section so Gravy and Serve lands on 14:00 (+30 min)
    res = await engine.storage.async_set_section_target_time(sec.id, "14:00")
    assert res["delta_minutes"] == 30
    assert res["shifted_count"] == 3
    assert engine.storage.alarms[a1.id].time == "11:30"
    assert engine.storage.alarms[a2.id].time == "12:00"
    assert engine.storage.alarms[a3.id].time == "14:00"

    # Shift earlier by -45 min
    shifted = await engine.storage.async_shift_section(sec.id, -45)
    assert shifted == 3
    assert engine.storage.alarms[a1.id].time == "10:45"
    assert engine.storage.alarms[a2.id].time == "11:15"
    assert engine.storage.alarms[a3.id].time == "13:15"

    # Persistence reload check
    reloaded = TimersStorage(fake_hass)
    await reloaded.async_load()
    assert reloaded.alarms[a3.id].time == "13:15"
    await engine.async_stop()


async def test_legacy_sunday_lunch_importer(fake_hass) -> None:
    # Populate simulated HA helpers and notify targets
    fake_hass.states.async_set("notify.everywhere_announce", "unknown", {"friendly_name": "Everywhere Announce"})
    fake_hass.states.async_set("notify.kitchen_echo_announce", "unknown", {"friendly_name": "Kitchen Echo Announce"})
    fake_hass.states.async_set("notify.living_room_echo_announce", "unknown", {"friendly_name": "Living Room Echo Announce"})
    fake_hass.services.async_register("notify", "mobile_app_phone_1", lambda c: None)
    fake_hass.services.async_register("notify", "mobile_app_phone_2", lambda c: None)

    fake_hass.states.async_set("input_datetime.switch_oven_on", "10:45:00", {"friendly_name": "Switch Oven On"})
    fake_hass.states.async_set("input_boolean.switch_oven_on", "on")
    fake_hass.states.async_set("input_datetime.gravy_and_serve", "13:30:00", {"friendly_name": "Gravy and Serve"})
    fake_hass.states.async_set("input_boolean.gravy_and_serve", "on")

    engine = await _make_engine(fake_hass)
    result = await engine.storage.async_import_legacy_sunday_lunch()

    assert result["imported_sections"] == ["Sunday Lunch", "Extra Sunday Lunch"]
    assert result["imported_alarms"] == 19
    assert set(result["imported_channels"]) == {
        "Alexa Announce",
        "Phone 1",
        "Phone 2",
    }

    # Verify imported times & enabled state from live helpers
    alarms_by_name = {a.name: a for a in engine.storage.alarms.values()}
    assert alarms_by_name["Switch Oven On"].time == "10:45"
    assert alarms_by_name["Switch Oven On"].enabled is True
    assert alarms_by_name["Gravy And Serve"].time == "13:30"

    # Verify anchor alarm was automatically set to Gravy And Serve
    sunday_sec = next(s for s in engine.storage.sections.values() if s.name == "Sunday Lunch")
    assert sunday_sec.anchor_alarm_id == alarms_by_name["Gravy And Serve"].id

    # Verify Alexa Announce uses individual entities (not notify.everywhere_announce) and phones auto-discovered
    ch_by_name = {c.name: c for c in engine.storage.channels.values()}
    assert ch_by_name["Alexa Announce"].config["entity_ids"] == [
        "notify.kitchen_echo_announce",
        "notify.living_room_echo_announce",
    ]
    assert ch_by_name["Alexa Announce"].config["message_template"] == "Alert: {name}"
    assert "notify.everywhere_announce" not in ch_by_name["Alexa Announce"].config["entity_ids"]
    assert ch_by_name["Phone 1"].config["service"] == "mobile_app_phone_1"
    assert ch_by_name["Phone 2"].config["service"] == "mobile_app_phone_2"
    await engine.async_stop()


async def test_alexa_announce_offline_and_error_isolation(fake_hass) -> None:
    """Offline or failing Alexa devices must not prevent other selected devices from announcing."""
    fake_hass.states.async_set("notify.kitchen_echo_announce", "unknown")
    fake_hass.states.async_set("notify.master_bedroom_echo_announce", "unavailable")
    fake_hass.states.async_set("notify.living_room_echo_announce", "unknown")

    delivered: list[str] = []

    def _send_message_handler(call) -> None:
        target_eid = call.target["entity_id"]
        if target_eid == "notify.kitchen_echo_announce":
            raise RuntimeError("Kitchen Echo timed out")
        delivered.append(target_eid)

    fake_hass.services.async_register("notify", "send_message", _send_message_handler)

    engine = await _make_engine(fake_hass)
    ch = await engine.storage.async_create_channel(
        name="Alexa Announce",
        channel_type=CHANNEL_TYPE_NOTIFY_ENTITY,
        enabled=True,
        is_default=True,
        config={
            "entity_ids": [
                "notify.everywhere_announce",
                "notify.kitchen_echo_announce",
                "notify.master_bedroom_echo_announce",
                "notify.living_room_echo_announce",
            ],
            "message_template": "Cooking alert: {name}",
        },
    )

    await engine.async_test_channel(ch.id)

    # notify.everywhere_announce excluded, master_bedroom skipped (unavailable),
    # kitchen raised an error, and living_room STILL received the announcement!
    assert delivered == ["notify.living_room_echo_announce"]
    targeted = [
        c["target"]["entity_id"]
        for c in fake_hass.services.calls
        if c["domain"] == "notify" and c["service"] == "send_message"
    ]
    assert "notify.everywhere_announce" not in targeted
    assert "notify.master_bedroom_echo_announce" not in targeted
    assert set(targeted) == {
        "notify.kitchen_echo_announce",
        "notify.living_room_echo_announce",
    }
    await engine.async_stop()


async def test_mobile_channel_targeting_notify_entity(fake_hass) -> None:
    """Mobile alarm channel targeting a modern notify.* entity uses notify.send_message cleanly."""
    fake_hass.states.async_set("notify.smart_watch", "unknown", {"friendly_name": "Smart Watch"})

    engine = await _make_engine(fake_hass)
    ch = await engine.storage.async_create_channel(
        name="Smart Watch",
        channel_type=CHANNEL_TYPE_MOBILE_APP,
        enabled=True,
        is_default=True,
        config={
            "service": "notify.smart_watch",
            "title_template": "⏰ {section}",
            "message_template": "{name}",
            "repeating": True,
            "repeat_count": 3,
            "repeat_interval": 2,
        },
    )

    await engine.async_test_channel(ch.id)
    await asyncio.sleep(0.05)

    send_calls = [
        c
        for c in fake_hass.services.calls
        if c["domain"] == "notify" and c["service"] == "send_message"
    ]
    assert len(send_calls) >= 1
    assert send_calls[0]["target"] == {"entity_id": "notify.smart_watch"}
    assert send_calls[0]["data"]["message"] == "Test Alert (Smart Watch)"

    # Stopping must NOT send literal 'clear_notification' to a notify.* entity
    await engine.async_stop_ringing()
    assert not any(
        c["data"].get("message") == "clear_notification"
        for c in fake_hass.services.calls
    )
    await engine.async_stop()


async def test_stop_on_dismiss_and_buttons_and_non_repeating_mobile(fake_hass) -> None:
    """Swiping away notification stops alarm, Stop/Snooze buttons work, and single mobile alerts don't loop."""
    fake_hass.services.async_register("notify", "mobile_app_phone_1", lambda c: None)
    engine = await _make_engine(fake_hass)
    entry = ConfigEntry(entry_id="btn_entry")
    entry.runtime_data = engine

    ch_rep = await engine.storage.async_create_channel(
        name="Primary Phone",
        channel_type=CHANNEL_TYPE_MOBILE_APP,
        enabled=True,
        config={
            "service": "mobile_app_phone_1",
            "repeating": True,
            "repeat_count": 5,
            "repeat_interval": 2,
            "stop_on_dismiss": True,
            "persistent": False,
        },
    )

    # 1. Swipe-dismiss via mobile_app_notification_cleared stops ringing alarm
    await engine.async_test_channel(ch_rep.id)
    await asyncio.sleep(0.05)
    assert len(engine.ringing_alarms) == 1
    ring_id = next(iter(engine.ringing_alarms.keys()))

    # Verify persistent was NOT set when persistent=False
    first_mobile = next(c for c in fake_hass.services.calls if c["service"] == "mobile_app_phone_1")
    assert "persistent" not in first_mobile["data"]["data"]

    fake_hass.bus.async_fire(
        "mobile_app_notification_cleared",
        {"tag": f"mc_timer_{ring_id}"},
    )
    await asyncio.sleep(0.05)
    assert len(engine.ringing_alarms) == 0

    # 2. StopAlarmButton & SnoozeAlarmButton entities
    stop_btn = StopAlarmButton(entry, engine)
    snooze_btn = SnoozeAlarmButton(entry, engine)

    await engine.async_test_channel(ch_rep.id)
    await asyncio.sleep(0.05)
    assert len(engine.ringing_alarms) == 1
    await snooze_btn.async_press()
    assert len(engine.ringing_alarms) == 0
    assert len(engine.storage.snoozed_alarms) == 1

    await engine.async_test_channel(ch_rep.id)
    await asyncio.sleep(0.05)
    assert len(engine.ringing_alarms) == 1
    await stop_btn.async_press()
    assert len(engine.ringing_alarms) == 0

    # 3. Non-repeating mobile channel fires once without entering ringing_alarms
    ch_once = await engine.storage.async_create_channel(
        name="Single Push",
        channel_type=CHANNEL_TYPE_MOBILE_APP,
        enabled=True,
        config={"service": "mobile_app_phone_1", "repeating": False},
    )
    before_calls = len(fake_hass.services.calls)
    await engine.async_test_channel(ch_once.id)
    assert len(engine.ringing_alarms) == 0
    assert len(fake_hass.services.calls) == before_calls + 1
    await engine.async_stop()


async def test_alarm_trigger_repeating_mobile_stop_and_snooze(fake_hass) -> None:
    dt_util._now_override = datetime(2026, 12, 6, 11, 30, 0, tzinfo=LONDON)  # Sunday
    engine = await _make_engine(fake_hass)

    await engine.storage.async_create_channel(
        name="Alexa Announce",
        channel_type=CHANNEL_TYPE_NOTIFY_ENTITY,
        enabled=True,
        is_default=True,
        config={"entity_ids": ["notify.kitchen_echo_announce"], "message_template": "Cooking alert: {name}"},
    )
    await engine.storage.async_create_channel(
        name="Primary Phone",
        channel_type=CHANNEL_TYPE_MOBILE_APP,
        enabled=True,
        is_default=True,
        show_quick_toggle=True,
        config={
            "service": "mobile_app_phone_1",
            "title_template": "🍳 {section}",
            "message_template": "{name}",
            "repeating": True,
            "repeat_count": 5,
            "repeat_interval": 2,
            "android_alarm_stream": True,
            "include_snooze": True,
        },
    )
    await engine.storage.async_create_channel(
        name="Kitchen TTS",
        channel_type=CHANNEL_TYPE_TTS,
        enabled=True,
        is_default=True,
        config={
            "tts_entity_id": "tts.google_en_com",
            "media_player_entity_id": "media_player.kitchen",
            "message_template": "{section}: {name}",
        },
    )
    await engine.storage.async_create_channel(
        name="Flash Light",
        channel_type=CHANNEL_TYPE_CUSTOM_ACTION,
        enabled=True,
        is_default=True,
        config={"service": "script.alarm_flash", "data": {"alarm": "{name}"}},
    )

    sec = await engine.storage.async_create_section("Sunday Lunch")
    one_shot = await engine.storage.async_create_alarm(sec.id, "Meat In", "11:30", enabled=True)
    recurring = await engine.storage.async_create_alarm(
        sec.id, "Weekly Roast Check", "11:30", enabled=True, days=[6]  # Sunday
    )

    # Fire minute tick
    await engine._async_on_minute_tick(dt_util.now())
    await asyncio.sleep(0.05)

    # One-shot auto-disarmed; recurring stays armed
    assert engine.storage.alarms[one_shot.id].enabled is False
    assert engine.storage.alarms[recurring.id].enabled is True

    # Two ringing alarms tracked independently
    assert len(engine.ringing_alarms) == 2

    # Check notify.send_message, mobile_app_phone_1, tts.speak, script.alarm_flash called
    called = [(c["domain"], c["service"]) for c in fake_hass.services.calls]
    assert ("notify", "send_message") in called
    assert ("notify", "mobile_app_phone_1") in called
    assert ("tts", "speak") in called
    assert ("script", "alarm_flash") in called

    # Verify Android alarm_stream & Stop/Snooze actions on mobile notification
    mobile_call = next(c for c in fake_hass.services.calls if c["service"] == "mobile_app_phone_1")
    assert mobile_call["data"]["data"]["channel"] == "alarm_stream"
    action_ids = [a["action"] for a in mobile_call["data"]["data"]["actions"]]
    assert any(a.startswith(ACTION_PREFIX_STOP) for a in action_ids)
    assert any(a.startswith(ACTION_PREFIX_SNOOZE) for a in action_ids)

    # Verify triggered event fired
    event_types = [e[0] for e in fake_hass.bus.fired]
    assert EVENT_ALARM_TRIGGERED in event_types

    # Snooze first ringing alarm via mobile action event
    ring_ids = list(engine.ringing_alarms.keys())
    fake_hass.bus.async_fire(
        "mobile_app_notification_action",
        {"action": f"{ACTION_PREFIX_SNOOZE}{ring_ids[0]}"},
    )
    await asyncio.sleep(0.05)
    assert ring_ids[0] not in engine.ringing_alarms
    assert len(engine.storage.snoozed_alarms) == 1
    assert any(e[0] == EVENT_ALARM_SNOOZED for e in fake_hass.bus.fired)

    # Stop second ringing alarm via mobile action event -> clears notification
    fake_hass.bus.async_fire(
        "mobile_app_notification_action",
        {"action": f"{ACTION_PREFIX_STOP}{ring_ids[1]}"},
    )
    await asyncio.sleep(0.05)
    assert len(engine.ringing_alarms) == 0
    assert any(e[0] == EVENT_ALARM_STOPPED for e in fake_hass.bus.fired)
    clear_calls = [
        c
        for c in fake_hass.services.calls
        if c["service"] == "mobile_app_phone_1"
        and c["data"].get("message") == "clear_notification"
    ]
    assert len(clear_calls) >= 2
    await engine.async_stop()


async def test_quick_timers_and_entities_and_services(fake_hass) -> None:
    dt_util._now_override = datetime(2026, 12, 1, 10, 0, 0, tzinfo=LONDON)
    engine = await _make_engine(fake_hass)
    entry = ConfigEntry(entry_id="test_entry")
    entry.runtime_data = engine

    ch = await engine.storage.async_create_channel(
        name="Primary Phone",
        channel_type=CHANNEL_TYPE_MOBILE_APP,
        enabled=True,
        show_quick_toggle=True,
        config={"service": "mobile_app_phone_1"},
    )
    sec = await engine.storage.async_create_section("Sunday Lunch")
    alm = await engine.storage.async_create_alarm(
        sec.id, "Meat In", "11:30", enabled=True, expose_entity=True
    )

    # Instantiate entities directly and verify values
    next_sensor = GlobalNextAlarmSensor(entry, engine)
    count_sensor = ActiveAlarmsCountSensor(entry, engine)
    qt_sensor = NextQuickTimerSensor(entry, engine)
    sec_sensor = SectionNextAlarmSensor(entry, engine, sec.id)
    ring_bs = RingingBinarySensor(entry, engine)
    ch_sw = ChannelToggleSwitch(entry, engine, ch.id)
    alm_sw = AlarmExposedSwitch(entry, engine, alm.id)

    assert next_sensor.native_value == "Meat In (11:30 AM)"
    assert sec_sensor.native_value == "Meat In (11:30 AM)"
    assert count_sensor.native_value == 1
    assert qt_sensor.native_value == "None"
    assert ring_bs.is_on is False
    assert ch_sw.is_on is True
    assert alm_sw.is_on is True

    # Start a 10-minute quick timer -> becomes earliest global alarm (10:10 AM)!
    qt = await engine.async_start_quick_timer(600, label="boil eggs")
    assert qt.label == "Boil Eggs"
    assert next_sensor.native_value == "Boil Eggs (10:10 AM)"
    assert qt_sensor.native_value == "Boil Eggs (10:10 AM)"
    assert count_sensor.native_value == 2

    # Pause, adjust +60s, resume, cancel
    paused = await engine.async_pause_quick_timer(qt.id)
    assert paused.paused is True
    adjusted = await engine.async_adjust_quick_timer(qt.id, 60)
    assert adjusted.remaining_seconds == 660
    resumed = await engine.async_resume_quick_timer(qt.id)
    assert resumed.paused is False
    await engine.async_cancel_quick_timer(qt.id)
    assert qt_sensor.native_value == "None"

    # Toggle switches
    await ch_sw.async_turn_off()
    assert engine.storage.channels[ch.id].enabled is False
    await alm_sw.async_turn_off()
    assert engine.storage.alarms[alm.id].enabled is False
    assert next_sensor.native_value == "None"

    # Register & invoke HA services by section name
    await async_register_services(fake_hass)
    await fake_hass.services.async_call(DOMAIN, "arm_section", {"section": "Sunday Lunch"})
    assert engine.storage.alarms[alm.id].enabled is True

    await fake_hass.services.async_call(
        DOMAIN, "shift_section", {"section": "Sunday Lunch", "minutes": 15}
    )
    assert engine.storage.alarms[alm.id].time == "11:45"

    await fake_hass.services.async_call(
        DOMAIN,
        "set_section_target_time",
        {"section": "Sunday Lunch", "target_time": "12:00"},
    )
    assert engine.storage.alarms[alm.id].time == "12:00"
    await engine.async_stop()


async def test_quick_timer_explicit_channel_selection(fake_hass) -> None:
    """Quick timer alerts only the channels explicitly selected, even if globally toggled off."""
    fake_hass.states.async_set("notify.kitchen_echo_announce", "unknown")
    fake_hass.services.async_register("notify", "mobile_app_phone_1", lambda c: None)
    fake_hass.services.async_register("notify", "mobile_app_phone_2", lambda c: None)

    engine = await _make_engine(fake_hass)
    ch_alexa = await engine.storage.async_create_channel(
        name="Alexa Announce",
        channel_type=CHANNEL_TYPE_NOTIFY_ENTITY,
        enabled=True,
        is_default=True,
        config={"entity_ids": ["notify.kitchen_echo_announce"]},
    )
    ch_phone1 = await engine.storage.async_create_channel(
        name="Phone 1",
        channel_type=CHANNEL_TYPE_MOBILE_APP,
        enabled=True,
        is_default=True,
        config={"service": "mobile_app_phone_1", "repeating": False},
    )
    ch_phone2 = await engine.storage.async_create_channel(
        name="Phone 2",
        channel_type=CHANNEL_TYPE_MOBILE_APP,
        enabled=False,
        is_default=False,
        config={"service": "mobile_app_phone_2", "repeating": False},
    )

    # Explicitly select ONLY Alexa Announce and Phone 2 (not Phone 1)
    qt = await engine.async_start_quick_timer(
        120,
        label="brew tea",
        channel_ids=[ch_alexa.id, ch_phone2.id],
    )
    assert qt.label == "Brew Tea"
    assert qt.channel_ids == [ch_alexa.id, ch_phone2.id]

    await engine._async_fire_quick_timer(qt.id)
    called_services = [(c["domain"], c["service"]) for c in fake_hass.services.calls]
    assert ("notify", "send_message") in called_services
    assert ("notify", "mobile_app_phone_2") in called_services
    assert ("notify", "mobile_app_phone_1") not in called_services
    _ = ch_phone1
    await engine.async_stop()


def test_services_yaml_valid() -> None:
    yaml_path = Path("custom_components/mc_ha_timers/services.yaml")
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    expected = {
        "arm_section",
        "disarm_section",
        "shift_section",
        "set_section_target_time",
        "set_alarm_state",
        "start_quick_timer",
        "cancel_quick_timer",
        "stop_ringing",
        "snooze_ringing",
    }
    assert set(data.keys()) == expected
