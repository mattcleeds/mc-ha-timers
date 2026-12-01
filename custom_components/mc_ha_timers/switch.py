"""Switch platform for MC Timers & Alarms (notification quick toggles + opt-in alarm switches)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_STATE_UPDATED, SIGNAL_SWITCHES_UPDATED
from .engine import TimersEngine
from .models import format_time_display


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    """Return shared DeviceInfo."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="MC Timers",
        manufacturer="MC Timers",
        model="Alarms & Timers Hub",
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up dynamic notification channel switches and opt-in per-alarm switches."""
    engine: TimersEngine = entry.runtime_data

    channel_switches: dict[str, ChannelToggleSwitch] = {}
    alarm_switches: dict[str, AlarmExposedSwitch] = {}

    initial: list[SwitchEntity] = []
    for ch in engine.storage.channels.values():
        if ch.show_quick_toggle:
            sw = ChannelToggleSwitch(entry, engine, ch.id)
            channel_switches[ch.id] = sw
            initial.append(sw)

    for alarm in engine.storage.alarms.values():
        if alarm.expose_entity:
            sw = AlarmExposedSwitch(entry, engine, alarm.id)
            alarm_switches[alarm.id] = sw
            initial.append(sw)

    if initial:
        async_add_entities(initial)

    @callback
    def _sync_switches() -> None:
        ent_reg = er.async_get(hass)
        to_add: list[SwitchEntity] = []

        # Sync notification channel quick toggles
        desired_channels = {
            cid for cid, ch in engine.storage.channels.items() if ch.show_quick_toggle
        }
        tracked_channels = set(channel_switches.keys())

        for cid in desired_channels - tracked_channels:
            sw = ChannelToggleSwitch(entry, engine, cid)
            channel_switches[cid] = sw
            to_add.append(sw)

        for cid in tracked_channels - desired_channels:
            sw = channel_switches.pop(cid)
            if sw.entity_id and ent_reg.async_get(sw.entity_id):
                ent_reg.async_remove(sw.entity_id)
            else:
                hass.async_create_task(sw.async_remove(force_remove=True))

        # Sync opt-in per-alarm switches
        desired_alarms = {
            aid for aid, alm in engine.storage.alarms.items() if alm.expose_entity
        }
        tracked_alarms = set(alarm_switches.keys())

        for aid in desired_alarms - tracked_alarms:
            sw = AlarmExposedSwitch(entry, engine, aid)
            alarm_switches[aid] = sw
            to_add.append(sw)

        for aid in tracked_alarms - desired_alarms:
            sw = alarm_switches.pop(aid)
            if sw.entity_id and ent_reg.async_get(sw.entity_id):
                ent_reg.async_remove(sw.entity_id)
            else:
                hass.async_create_task(sw.async_remove(force_remove=True))

        if to_add:
            async_add_entities(to_add)

        for sw in channel_switches.values():
            sw.async_write_ha_state()
        for sw in alarm_switches.values():
            sw.async_write_ha_state()

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_SWITCHES_UPDATED, _sync_switches)
    )


class _BaseTimerSwitch(SwitchEntity):
    """Base switch for MC Timers."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, engine: TimersEngine) -> None:
        self._entry = entry
        self._engine = engine
        self._attr_device_info = _device_info(entry)

    async def async_added_to_hass(self) -> None:
        """Subscribe to state updates."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_STATE_UPDATED,
                self._handle_state_update,
            )
        )

    @callback
    def _handle_state_update(self) -> None:
        self.async_write_ha_state()


class ChannelToggleSwitch(_BaseTimerSwitch):
    """Switch to toggle a notification channel on/off (e.g. mobile alerts)."""

    def __init__(
        self,
        entry: ConfigEntry,
        engine: TimersEngine,
        channel_id: str,
    ) -> None:
        super().__init__(entry, engine)
        self._channel_id = channel_id
        self._attr_unique_id = f"{entry.entry_id}_channel_{channel_id}"

    @property
    def name(self) -> str:
        ch = self._engine.storage.channels.get(self._channel_id)
        return f"Notify {ch.name}" if ch else f"Notify {self._channel_id}"

    @property
    def icon(self) -> str:
        ch = self._engine.storage.channels.get(self._channel_id)
        return ch.icon if ch and ch.icon else "mdi:bell-ring"

    @property
    def is_on(self) -> bool:
        ch = self._engine.storage.channels.get(self._channel_id)
        return bool(ch.enabled) if ch else False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ch = self._engine.storage.channels.get(self._channel_id)
        if not ch:
            return {}
        return {
            "channel_id": ch.id,
            "channel_type": ch.type,
            "is_default": ch.is_default,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._engine.storage.async_update_channel(self._channel_id, enabled=True)
        self._engine.notify_update()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._engine.storage.async_update_channel(self._channel_id, enabled=False)
        self._engine.notify_update()


class AlarmExposedSwitch(_BaseTimerSwitch):
    """Opt-in switch entity for arming/disarming an individual alarm."""

    def __init__(
        self,
        entry: ConfigEntry,
        engine: TimersEngine,
        alarm_id: str,
    ) -> None:
        super().__init__(entry, engine)
        self._alarm_id = alarm_id
        self._attr_unique_id = f"{entry.entry_id}_alarm_{alarm_id}"

    @property
    def name(self) -> str:
        alarm = self._engine.storage.alarms.get(self._alarm_id)
        return f"Alarm {alarm.name}" if alarm else f"Alarm {self._alarm_id}"

    @property
    def icon(self) -> str:
        alarm = self._engine.storage.alarms.get(self._alarm_id)
        if alarm and alarm.icon:
            return alarm.icon
        return "mdi:alarm-check" if self.is_on else "mdi:alarm-off"

    @property
    def is_on(self) -> bool:
        alarm = self._engine.storage.alarms.get(self._alarm_id)
        return bool(alarm.enabled) if alarm else False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        alarm = self._engine.storage.alarms.get(self._alarm_id)
        if not alarm:
            return {}
        sec = self._engine.storage.sections.get(alarm.section_id)
        return {
            "alarm_id": alarm.id,
            "section_id": alarm.section_id,
            "section_name": sec.name if sec else None,
            "time": alarm.time,
            "formatted_time": format_time_display(
                alarm.time, self._engine.storage.time_format
            ),
            "days": alarm.days,
            "repeating": bool(alarm.days),
            "notes": alarm.notes,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._engine.storage.async_set_alarm_enabled(self._alarm_id, True)
        self._engine.notify_update()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._engine.storage.async_set_alarm_enabled(self._alarm_id, False)
        self._engine.notify_update()
