"""Home Assistant service handlers for MC Timers & Alarms."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .engine import TimersEngine

SERVICE_ARM_SECTION = "arm_section"
SERVICE_DISARM_SECTION = "disarm_section"
SERVICE_SHIFT_SECTION = "shift_section"
SERVICE_SET_SECTION_TARGET_TIME = "set_section_target_time"
SERVICE_SET_ALARM_STATE = "set_alarm_state"
SERVICE_START_QUICK_TIMER = "start_quick_timer"
SERVICE_CANCEL_QUICK_TIMER = "cancel_quick_timer"
SERVICE_STOP_RINGING = "stop_ringing"
SERVICE_SNOOZE_RINGING = "snooze_ringing"

ALL_SERVICES = (
    SERVICE_ARM_SECTION,
    SERVICE_DISARM_SECTION,
    SERVICE_SHIFT_SECTION,
    SERVICE_SET_SECTION_TARGET_TIME,
    SERVICE_SET_ALARM_STATE,
    SERVICE_START_QUICK_TIMER,
    SERVICE_CANCEL_QUICK_TIMER,
    SERVICE_STOP_RINGING,
    SERVICE_SNOOZE_RINGING,
)


def _get_engine(hass: HomeAssistant) -> TimersEngine:
    domain_data = hass.data.get(DOMAIN, {})
    engine: TimersEngine | None = domain_data.get("engine")
    if engine is None:
        raise HomeAssistantError("MC Timers & Alarms is not loaded")
    return engine


def _resolve_section_id(engine: TimersEngine, section_ref: str) -> str:
    """Resolve a section by exact ID or case-insensitive name."""
    if section_ref in engine.storage.sections:
        return section_ref
    lower = section_ref.strip().lower()
    for sec in engine.storage.sections.values():
        if sec.name.strip().lower() == lower:
            return sec.id
    raise HomeAssistantError(f"Section not found: {section_ref}")


def _resolve_alarm_id(engine: TimersEngine, alarm_ref: str) -> str:
    """Resolve an alarm by exact ID or case-insensitive name."""
    if alarm_ref in engine.storage.alarms:
        return alarm_ref
    lower = alarm_ref.strip().lower()
    for alarm in engine.storage.alarms.values():
        if alarm.name.strip().lower() == lower:
            return alarm.id
    raise HomeAssistantError(f"Alarm not found: {alarm_ref}")


def _resolve_channel_ids(engine: TimersEngine, channel_refs: list[str] | None) -> list[str] | None:
    """Resolve channel IDs or case-insensitive channel names."""
    if channel_refs is None:
        return None
    resolved: list[str] = []
    for ref in channel_refs:
        if ref in engine.storage.channels:
            resolved.append(ref)
            continue
        lower = ref.strip().lower()
        match = next(
            (c.id for c in engine.storage.channels.values() if c.name.strip().lower() == lower),
            None,
        )
        if match:
            resolved.append(match)
        else:
            raise HomeAssistantError(f"Notification channel not found: {ref}")
    return resolved


async def async_register_services(hass: HomeAssistant) -> None:
    """Register all integration services."""

    async def handle_arm_section(call: ServiceCall) -> None:
        engine = _get_engine(hass)
        sec_id = _resolve_section_id(engine, call.data["section"])
        await engine.storage.async_set_section_armed(sec_id, True)
        engine.notify_update()

    async def handle_disarm_section(call: ServiceCall) -> None:
        engine = _get_engine(hass)
        sec_id = _resolve_section_id(engine, call.data["section"])
        await engine.storage.async_set_section_armed(sec_id, False)
        engine.notify_update()

    async def handle_shift_section(call: ServiceCall) -> None:
        engine = _get_engine(hass)
        sec_id = _resolve_section_id(engine, call.data["section"])
        await engine.storage.async_shift_section(sec_id, int(call.data["minutes"]))
        engine.notify_update()

    async def handle_set_target_time(call: ServiceCall) -> None:
        engine = _get_engine(hass)
        sec_id = _resolve_section_id(engine, call.data["section"])
        anchor_ref = call.data.get("anchor_alarm")
        anchor_id = _resolve_alarm_id(engine, anchor_ref) if anchor_ref else None
        try:
            await engine.storage.async_set_section_target_time(
                section_id=sec_id,
                target_time=str(call.data["target_time"]),
                anchor_alarm_id=anchor_id,
            )
        except (ValueError, KeyError) as err:
            raise HomeAssistantError(str(err)) from err
        engine.notify_update()

    async def handle_set_alarm_state(call: ServiceCall) -> None:
        engine = _get_engine(hass)
        alarm_id = _resolve_alarm_id(engine, call.data["alarm"])
        await engine.storage.async_set_alarm_enabled(alarm_id, bool(call.data["enabled"]))
        engine.notify_update()

    async def handle_start_quick_timer(call: ServiceCall) -> None:
        engine = _get_engine(hass)
        duration = int(call.data["duration_seconds"])
        label = str(call.data.get("label", ""))
        raw_channels = call.data.get("channels")
        channel_ids = _resolve_channel_ids(engine, raw_channels) if raw_channels is not None else None
        await engine.async_start_quick_timer(
            duration_seconds=duration,
            label=label,
            channel_ids=channel_ids,
        )

    async def handle_cancel_quick_timer(call: ServiceCall) -> None:
        engine = _get_engine(hass)
        await engine.async_cancel_quick_timer(str(call.data["timer_id"]))

    async def handle_stop_ringing(call: ServiceCall) -> None:
        engine = _get_engine(hass)
        ring_id = call.data.get("ring_id")
        await engine.async_stop_ringing(str(ring_id) if ring_id else None)

    async def handle_snooze_ringing(call: ServiceCall) -> None:
        engine = _get_engine(hass)
        ring_id = call.data.get("ring_id")
        minutes = call.data.get("minutes")
        await engine.async_snooze_ringing(
            ring_id=str(ring_id) if ring_id else None,
            minutes=int(minutes) if minutes is not None else None,
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_ARM_SECTION,
        handle_arm_section,
        schema=vol.Schema({vol.Required("section"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DISARM_SECTION,
        handle_disarm_section,
        schema=vol.Schema({vol.Required("section"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SHIFT_SECTION,
        handle_shift_section,
        schema=vol.Schema(
            {
                vol.Required("section"): cv.string,
                vol.Required("minutes"): vol.Coerce(int),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_SECTION_TARGET_TIME,
        handle_set_target_time,
        schema=vol.Schema(
            {
                vol.Required("section"): cv.string,
                vol.Required("target_time"): cv.string,
                vol.Optional("anchor_alarm"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_ALARM_STATE,
        handle_set_alarm_state,
        schema=vol.Schema(
            {
                vol.Required("alarm"): cv.string,
                vol.Required("enabled"): cv.boolean,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_START_QUICK_TIMER,
        handle_start_quick_timer,
        schema=vol.Schema(
            {
                vol.Required("duration_seconds"): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=86400)
                ),
                vol.Optional("label", default=""): cv.string,
                vol.Optional("channels"): [cv.string],
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CANCEL_QUICK_TIMER,
        handle_cancel_quick_timer,
        schema=vol.Schema({vol.Required("timer_id"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_STOP_RINGING,
        handle_stop_ringing,
        schema=vol.Schema({vol.Optional("ring_id"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SNOOZE_RINGING,
        handle_snooze_ringing,
        schema=vol.Schema(
            {
                vol.Optional("ring_id"): cv.string,
                vol.Optional("minutes"): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=120)
                ),
            }
        ),
    )


async def async_unregister_services(hass: HomeAssistant) -> None:
    """Remove all integration services."""
    for srv in ALL_SERVICES:
        if hass.services.has_service(DOMAIN, srv):
            hass.services.async_remove(DOMAIN, srv)
