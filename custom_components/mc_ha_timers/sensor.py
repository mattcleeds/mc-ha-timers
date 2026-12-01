"""Sensor platform for MC Timers & Alarms."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_SECTIONS_UPDATED, SIGNAL_STATE_UPDATED
from .engine import TimersEngine


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    """Return shared DeviceInfo for MC Timers entities."""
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
    """Set up MC Timers sensors including dynamic per-section next alarm sensors."""
    engine: TimersEngine = entry.runtime_data

    global_entities: list[SensorEntity] = [
        GlobalNextAlarmSensor(entry, engine),
        ActiveAlarmsCountSensor(entry, engine),
        NextQuickTimerSensor(entry, engine),
    ]

    section_entities: dict[str, SectionNextAlarmSensor] = {}
    for sec in engine.storage.get_sections_sorted():
        sensor = SectionNextAlarmSensor(entry, engine, sec.id)
        section_entities[sec.id] = sensor
        global_entities.append(sensor)

    async_add_entities(global_entities)

    @callback
    def _sync_sections() -> None:
        current_ids = set(engine.storage.sections.keys())
        tracked_ids = set(section_entities.keys())

        # Add newly created sections
        to_add: list[SensorEntity] = []
        for sec_id in current_ids - tracked_ids:
            sensor = SectionNextAlarmSensor(entry, engine, sec_id)
            section_entities[sec_id] = sensor
            to_add.append(sensor)
        if to_add:
            async_add_entities(to_add)

        # Remove deleted sections cleanly from entity registry
        ent_reg = er.async_get(hass)
        for sec_id in tracked_ids - current_ids:
            sensor = section_entities.pop(sec_id)
            if sensor.entity_id and ent_reg.async_get(sensor.entity_id):
                ent_reg.async_remove(sensor.entity_id)
            else:
                hass.async_create_task(sensor.async_remove(force_remove=True))

        # Refresh names/icons on remaining section sensors
        for sensor in section_entities.values():
            sensor.async_write_ha_state()

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_SECTIONS_UPDATED, _sync_sections)
    )


class _BaseTimerSensor(SensorEntity):
    """Base class for MC Timers sensors."""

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
        """Push updated state to Home Assistant."""
        self.async_write_ha_state()


class GlobalNextAlarmSensor(_BaseTimerSensor):
    """Global next alarm sensor (drop-in replacement for sensor.next_cooking_alarm)."""

    _attr_name = "Next Alarm"
    _attr_icon = "mdi:alarm"

    def __init__(self, entry: ConfigEntry, engine: TimersEngine) -> None:
        super().__init__(entry, engine)
        self._attr_unique_id = f"{entry.entry_id}_next_alarm"

    @property
    def native_value(self) -> str:
        """Return 'Alarm Name (H:MM AM/PM)' or 'None'."""
        info = self._engine.get_next_alarm_info()
        if not info:
            return "None"
        return str(info["formatted_state"])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return rich metadata for dashboards and automations."""
        include_qt = bool(
            self._engine.storage.settings.get(
                "include_quick_timers_in_next_alarm", True
            )
        )
        upcoming = self._engine.get_upcoming_entries(
            section_id=None,
            include_quick_timers=include_qt,
            include_snoozes=True,
        )
        first = upcoming[0] if upcoming else None
        return {
            "alarm_id": first["id"] if first else None,
            "alarm_name": first["name"] if first else None,
            "section_id": first["section_id"] if first else None,
            "section_name": first["section_name"] if first else None,
            "time": first["time"] if first else None,
            "formatted_time": first["formatted_time"] if first else None,
            "next_trigger": first["next_trigger"] if first else None,
            "kind": first["kind"] if first else None,
            "upcoming_count": len(upcoming),
            "upcoming": upcoming[:8],
        }


class ActiveAlarmsCountSensor(_BaseTimerSensor):
    """Total number of currently armed alarms, running timers, and snoozed alarms."""

    _attr_name = "Active Alarms"
    _attr_icon = "mdi:counter"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry: ConfigEntry, engine: TimersEngine) -> None:
        super().__init__(entry, engine)
        self._attr_unique_id = f"{entry.entry_id}_active_alarms"

    @property
    def native_value(self) -> int:
        """Return total active alarms + running timers + snoozes."""
        armed = sum(1 for a in self._engine.storage.alarms.values() if a.enabled)
        running_timers = sum(
            1 for q in self._engine.storage.quick_timers.values() if not q.paused
        )
        snoozed = len(self._engine.storage.snoozed_alarms)
        return armed + running_timers + snoozed

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Breakdown by type and section."""
        by_section: dict[str, int] = {}
        for sec in self._engine.storage.get_sections_sorted():
            by_section[sec.name] = sum(
                1
                for a in self._engine.storage.alarms.values()
                if a.section_id == sec.id and a.enabled
            )
        return {
            "armed_alarms": sum(
                1 for a in self._engine.storage.alarms.values() if a.enabled
            ),
            "running_quick_timers": sum(
                1 for q in self._engine.storage.quick_timers.values() if not q.paused
            ),
            "paused_quick_timers": sum(
                1 for q in self._engine.storage.quick_timers.values() if q.paused
            ),
            "snoozed_alarms": len(self._engine.storage.snoozed_alarms),
            "by_section": by_section,
        }


class NextQuickTimerSensor(_BaseTimerSensor):
    """Next completing quick timer."""

    _attr_name = "Next Quick Timer"
    _attr_icon = "mdi:timer-sand"

    def __init__(self, entry: ConfigEntry, engine: TimersEngine) -> None:
        super().__init__(entry, engine)
        self._attr_unique_id = f"{entry.entry_id}_next_quick_timer"

    @property
    def native_value(self) -> str:
        """Return next quick timer formatted string or 'None'."""
        info = self._engine.get_next_quick_timer_info()
        if not info:
            return "None"
        return str(info["formatted_state"])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return active quick timers list."""
        info = self._engine.get_next_quick_timer_info()
        return {
            "timer_id": info["id"] if info else None,
            "label": info["name"] if info else None,
            "finishes_at": info["next_trigger"] if info else None,
            "active_timers": [
                q.to_dict() for q in self._engine.storage.quick_timers.values()
            ],
        }


class SectionNextAlarmSensor(_BaseTimerSensor):
    """Dynamic per-section next alarm sensor."""

    def __init__(
        self,
        entry: ConfigEntry,
        engine: TimersEngine,
        section_id: str,
    ) -> None:
        super().__init__(entry, engine)
        self._section_id = section_id
        self._attr_unique_id = f"{entry.entry_id}_section_{section_id}_next_alarm"

    @property
    def name(self) -> str:
        """Return dynamic sensor name based on section."""
        sec = self._engine.storage.sections.get(self._section_id)
        sec_name = sec.name if sec else self._section_id
        return f"{sec_name} Next Alarm"

    @property
    def icon(self) -> str:
        """Return section icon."""
        sec = self._engine.storage.sections.get(self._section_id)
        return sec.icon if sec and sec.icon else "mdi:alarm"

    @property
    def native_value(self) -> str:
        """Return next armed alarm in this section or 'None'."""
        info = self._engine.get_next_alarm_info(section_id=self._section_id)
        if not info:
            return "None"
        return str(info["formatted_state"])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return section stats and upcoming alarms."""
        sec = self._engine.storage.sections.get(self._section_id)
        alarms = self._engine.storage.get_section_alarms(self._section_id)
        upcoming = self._engine.get_upcoming_entries(
            section_id=self._section_id,
            include_quick_timers=False,
            include_snoozes=True,
        )
        first = upcoming[0] if upcoming else None
        return {
            "section_id": self._section_id,
            "section_name": sec.name if sec else None,
            "alarm_id": first["id"] if first else None,
            "alarm_name": first["name"] if first else None,
            "time": first["time"] if first else None,
            "formatted_time": first["formatted_time"] if first else None,
            "next_trigger": first["next_trigger"] if first else None,
            "armed_count": sum(1 for a in alarms if a.enabled),
            "total_count": len(alarms),
            "upcoming": upcoming[:8],
        }
