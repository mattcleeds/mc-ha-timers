"""Binary sensor platform for MC Timers & Alarms."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_STATE_UPDATED
from .engine import TimersEngine


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up MC Timers binary sensors."""
    engine: TimersEngine = entry.runtime_data
    async_add_entities([RingingBinarySensor(entry, engine)])


class RingingBinarySensor(BinarySensorEntity):
    """Binary sensor indicating whether any alarm or timer is actively ringing."""

    _attr_has_entity_name = True
    _attr_name = "Alarm Ringing"
    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.SOUND

    def __init__(self, entry: ConfigEntry, engine: TimersEngine) -> None:
        self._entry = entry
        self._engine = engine
        self._attr_unique_id = f"{entry.entry_id}_ringing"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="MC Timers",
            manufacturer="MC Timers",
            model="Alarms & Timers Hub",
        )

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
        """Push updated state."""
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        """Return True if one or more alarms are ringing."""
        return len(self._engine.ringing_alarms) > 0

    @property
    def icon(self) -> str:
        """Return ringing or idle bell icon."""
        return "mdi:bell-ring" if self.is_on else "mdi:bell-outline"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return details of currently ringing alarms."""
        ringing_list = [r.to_dict() for r in self._engine.ringing_alarms.values()]
        return {
            "ringing_count": len(ringing_list),
            "ringing_alarms": ringing_list,
        }
