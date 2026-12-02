"""Button platform for MC Timers & Alarms (Stop & Snooze buttons for dashboards and Wear OS tiles)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .engine import TimersEngine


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
    """Set up Stop & Snooze button entities."""
    engine: TimersEngine = entry.runtime_data
    async_add_entities(
        [
            StopAlarmButton(entry, engine),
            SnoozeAlarmButton(entry, engine),
        ]
    )


class StopAlarmButton(ButtonEntity):
    """Button to stop all currently ringing alarms (great for Wear OS / watch tiles)."""

    _attr_has_entity_name = True
    _attr_name = "Stop Alarm"
    _attr_icon = "mdi:alarm-off"

    def __init__(self, entry: ConfigEntry, engine: TimersEngine) -> None:
        self._engine = engine
        self._attr_unique_id = f"{entry.entry_id}_stop_alarm"
        self._attr_device_info = _device_info(entry)

    async def async_press(self) -> None:
        """Stop all ringing alarms and clear mobile notifications."""
        await self._engine.async_stop_ringing(None)


class SnoozeAlarmButton(ButtonEntity):
    """Button to snooze all currently ringing alarms."""

    _attr_has_entity_name = True
    _attr_name = "Snooze Alarm"
    _attr_icon = "mdi:alarm-snooze"

    def __init__(self, entry: ConfigEntry, engine: TimersEngine) -> None:
        self._engine = engine
        self._attr_unique_id = f"{entry.entry_id}_snooze_alarm"
        self._attr_device_info = _device_info(entry)

    async def async_press(self) -> None:
        """Snooze all ringing alarms using the configured default snooze duration."""
        await self._engine.async_snooze_ringing(None)
