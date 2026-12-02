"""Persistent storage manager for MC Timers & Alarms."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CHANNEL_TYPE_MOBILE_APP,
    CHANNEL_TYPE_NOTIFY_ENTITY,
    DEFAULT_QUICK_TIMER_PRESETS,
    DEFAULT_SECTION_SORT,
    DEFAULT_SNOOZE_MINUTES,
    DEFAULT_TIME_FORMAT,
    EXCLUDED_NOTIFY_ENTITIES,
    LEGACY_EXTRA_SUNDAY_LUNCH_IDS,
    LEGACY_SUNDAY_LUNCH_IDS,
    SECTION_SORT_NAME_ASC,
    SECTION_SORT_NAME_DESC,
    SECTION_SORT_OPTIONS,
    SECTION_SORT_TIME_DESC,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .models import (
    Alarm,
    NotificationChannel,
    QuickTimer,
    Section,
    SnoozedAlarm,
    new_id,
    normalize_days,
    normalize_time_str,
    shift_time_str,
    time_to_minutes,
    to_title_case,
)

_LOGGER = logging.getLogger(__name__)


class TimersStorage:
    """Manages persistent state for sections, alarms, channels, and quick timers."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.sections: dict[str, Section] = {}
        self.alarms: dict[str, Alarm] = {}
        self.channels: dict[str, NotificationChannel] = {}
        self.quick_timers: dict[str, QuickTimer] = {}
        self.snoozed_alarms: dict[str, SnoozedAlarm] = {}
        self.quick_timer_presets: list[int] = list(DEFAULT_QUICK_TIMER_PRESETS)
        self.settings: dict[str, Any] = {
            "time_format": DEFAULT_TIME_FORMAT,
            "default_snooze_minutes": DEFAULT_SNOOZE_MINUTES,
            "include_quick_timers_in_next_alarm": True,
        }
        self.is_new: bool = False

    async def async_load(self) -> None:
        """Load data from Home Assistant storage."""
        raw = await self._store.async_load()
        if not raw:
            self.is_new = True
            await self.async_save()
            return
        self.is_new = False

        self.sections = {}
        for sec_data in raw.get("sections", []):
            try:
                sec = Section.from_dict(sec_data)
                self.sections[sec.id] = sec
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Skipping invalid section in storage: %s", err)

        self.alarms = {}
        for alarm_data in raw.get("alarms", []):
            try:
                alarm = Alarm.from_dict(alarm_data)
                if alarm.section_id in self.sections:
                    self.alarms[alarm.id] = alarm
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Skipping invalid alarm in storage: %s", err)

        self.channels = {}
        for ch_data in raw.get("channels", []):
            try:
                ch = NotificationChannel.from_dict(ch_data)
                self.channels[ch.id] = ch
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Skipping invalid channel in storage: %s", err)

        self.quick_timers = {}
        for qt_data in raw.get("quick_timers", []):
            try:
                qt = QuickTimer.from_dict(qt_data)
                self.quick_timers[qt.id] = qt
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Skipping invalid quick timer in storage: %s", err)

        self.snoozed_alarms = {}
        for sn_data in raw.get("snoozed_alarms", []):
            try:
                sn = SnoozedAlarm.from_dict(sn_data)
                self.snoozed_alarms[sn.id] = sn
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Skipping invalid snoozed alarm in storage: %s", err)

        presets = raw.get("quick_timer_presets")
        if isinstance(presets, list) and presets:
            self.quick_timer_presets = [
                max(5, int(p)) for p in presets if isinstance(p, (int, float))
            ]

        stored_settings = raw.get("settings")
        if isinstance(stored_settings, dict):
            self.settings.update(stored_settings)

    async def async_save(self) -> None:
        """Persist current data to storage."""
        payload = {
            "sections": [s.to_dict() for s in self.get_sections_sorted()],
            "alarms": [a.to_dict() for a in self.alarms.values()],
            "channels": [c.to_dict() for c in self.channels.values()],
            "quick_timers": [q.to_dict() for q in self.quick_timers.values()],
            "snoozed_alarms": [s.to_dict() for s in self.snoozed_alarms.values()],
            "quick_timer_presets": self.quick_timer_presets,
            "settings": self.settings,
        }
        await self._store.async_save(payload)

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------

    def get_sections_sorted(self) -> list[Section]:
        """Return all sections ordered by sort_order then name."""
        return sorted(
            self.sections.values(),
            key=lambda s: (s.sort_order, s.name.lower()),
        )

    def get_section_alarms(self, section_id: str) -> list[Alarm]:
        """Return alarms in a section sorted according to the section's sort_by setting."""
        sec = self.sections.get(section_id)
        sort_by = sec.sort_by if sec else DEFAULT_SECTION_SORT
        sec_alarms = [a for a in self.alarms.values() if a.section_id == section_id]

        if sort_by == SECTION_SORT_TIME_DESC:
            return sorted(
                sec_alarms,
                key=lambda a: (-time_to_minutes(a.time), a.name.lower()),
            )
        if sort_by == SECTION_SORT_NAME_ASC:
            return sorted(
                sec_alarms,
                key=lambda a: (a.name.lower(), time_to_minutes(a.time)),
            )
        if sort_by == SECTION_SORT_NAME_DESC:
            return sorted(
                sec_alarms,
                key=lambda a: a.name.lower(),
                reverse=True,
            )
        return sorted(
            sec_alarms,
            key=lambda a: (time_to_minutes(a.time), a.name.lower()),
        )

    def resolve_channel_ids_for_alarm(self, alarm: Alarm) -> list[str]:
        """Resolve effective notification channel IDs for an alarm.

        Precedence:
        1. Alarm's own channel_ids (when not None)
        2. Parent section's channel_ids (when non-empty)
        3. All channels with is_default=True
        """
        if alarm.channel_ids is not None:
            return [cid for cid in alarm.channel_ids if cid in self.channels]
        section = self.sections.get(alarm.section_id)
        if section and section.channel_ids:
            return [cid for cid in section.channel_ids if cid in self.channels]
        return self.get_default_channel_ids()

    def get_default_channel_ids(self) -> list[str]:
        """Return IDs of channels marked as default."""
        return [c.id for c in self.channels.values() if c.is_default]

    def resolve_snooze_minutes(self, alarm: Alarm | None = None) -> int:
        """Return effective snooze duration in minutes."""
        if alarm is not None and alarm.snooze_minutes is not None:
            return max(1, int(alarm.snooze_minutes))
        return max(1, int(self.settings.get("default_snooze_minutes", DEFAULT_SNOOZE_MINUTES)))

    @property
    def time_format(self) -> str:
        """Return configured time display format ('12h' or '24h')."""
        fmt = self.settings.get("time_format", DEFAULT_TIME_FORMAT)
        return "24h" if fmt == "24h" else "12h"

    def serialize_full_state(self, ringing: list[dict[str, Any]]) -> dict[str, Any]:
        """Return complete state snapshot for the frontend panel."""
        return {
            "sections": [s.to_dict() for s in self.get_sections_sorted()],
            "alarms": [
                a.to_dict()
                for a in sorted(
                    self.alarms.values(),
                    key=lambda x: (time_to_minutes(x.time), x.name.lower()),
                )
            ],
            "channels": [c.to_dict() for c in self.channels.values()],
            "quick_timers": [q.to_dict() for q in self.quick_timers.values()],
            "snoozed_alarms": [s.to_dict() for s in self.snoozed_alarms.values()],
            "ringing_alarms": ringing,
            "quick_timer_presets": list(self.quick_timer_presets),
            "settings": dict(self.settings),
        }

    # ------------------------------------------------------------------
    # Section CRUD & Bulk Operations
    # ------------------------------------------------------------------

    async def async_create_section(
        self,
        name: str,
        icon: str = "mdi:alarm",
        color: str = "",
        channel_ids: list[str] | None = None,
        notes: str = "",
        sort_by: str = DEFAULT_SECTION_SORT,
        section_id: str | None = None,
    ) -> Section:
        """Create and persist a new section."""
        clean_name = to_title_case(name)
        if not clean_name:
            raise ValueError("Section name cannot be empty")
        sec_id = section_id or new_id("sec")
        sort_order = max((s.sort_order for s in self.sections.values()), default=-1) + 1
        sec = Section(
            id=sec_id,
            name=clean_name,
            icon=icon.strip() or "mdi:alarm",
            color=color.strip(),
            sort_order=sort_order,
            sort_by=sort_by if sort_by in SECTION_SORT_OPTIONS else DEFAULT_SECTION_SORT,
            channel_ids=[c for c in (channel_ids or []) if c in self.channels],
            notes=notes.strip(),
        )
        self.sections[sec.id] = sec
        await self.async_save()
        return sec

    async def async_update_section(
        self,
        section_id: str,
        **updates: Any,
    ) -> Section:
        """Update an existing section."""
        sec = self.sections.get(section_id)
        if not sec:
            raise KeyError(f"Section not found: {section_id}")

        if "name" in updates:
            clean_name = to_title_case(str(updates["name"]))
            if not clean_name:
                raise ValueError("Section name cannot be empty")
            sec.name = clean_name
        if "icon" in updates:
            sec.icon = str(updates["icon"]).strip() or "mdi:alarm"
        if "color" in updates:
            sec.color = str(updates["color"]).strip()
        if "notes" in updates:
            sec.notes = str(updates["notes"]).strip()
        if "sort_order" in updates:
            sec.sort_order = int(updates["sort_order"])
        if "sort_by" in updates:
            raw_sort = str(updates["sort_by"])
            if raw_sort not in SECTION_SORT_OPTIONS:
                raise ValueError(f"Invalid sort_by option: {raw_sort}")
            sec.sort_by = raw_sort
        if "channel_ids" in updates:
            sec.channel_ids = [
                str(c) for c in (updates["channel_ids"] or []) if str(c) in self.channels
            ]
        if "anchor_alarm_id" in updates:
            anchor_id = updates["anchor_alarm_id"]
            if anchor_id and (
                anchor_id not in self.alarms
                or self.alarms[anchor_id].section_id != section_id
            ):
                raise ValueError("Anchor alarm must belong to this section")
            sec.anchor_alarm_id = str(anchor_id) if anchor_id else None

        await self.async_save()
        return sec

    async def async_delete_section(self, section_id: str) -> list[str]:
        """Delete a section and all alarms in it. Returns deleted alarm IDs."""
        if section_id not in self.sections:
            raise KeyError(f"Section not found: {section_id}")
        del self.sections[section_id]
        deleted_alarms = [
            aid for aid, a in list(self.alarms.items()) if a.section_id == section_id
        ]
        for aid in deleted_alarms:
            del self.alarms[aid]
        await self.async_save()
        return deleted_alarms

    async def async_reorder_sections(self, ordered_ids: list[str]) -> None:
        """Update sort_order for sections."""
        for idx, sec_id in enumerate(ordered_ids):
            if sec_id in self.sections:
                self.sections[sec_id].sort_order = idx
        await self.async_save()

    async def async_set_section_armed(self, section_id: str, enabled: bool) -> int:
        """Arm or disarm every alarm in a section. Returns count of alarms affected."""
        if section_id not in self.sections:
            raise KeyError(f"Section not found: {section_id}")
        count = 0
        for alarm in self.alarms.values():
            if alarm.section_id == section_id:
                alarm.enabled = enabled
                count += 1
        await self.async_save()
        return count

    async def async_shift_section(self, section_id: str, delta_minutes: int) -> int:
        """Shift every alarm in a section by delta_minutes. Returns number shifted."""
        if section_id not in self.sections:
            raise KeyError(f"Section not found: {section_id}")
        delta = int(delta_minutes)
        if delta == 0:
            return 0
        count = 0
        for alarm in self.alarms.values():
            if alarm.section_id == section_id:
                alarm.time = shift_time_str(alarm.time, delta)
                count += 1
        await self.async_save()
        return count

    async def async_set_section_target_time(
        self,
        section_id: str,
        target_time: str,
        anchor_alarm_id: str | None = None,
    ) -> dict[str, Any]:
        """Shift all alarms in a section so the anchor alarm lands on target_time.

        If anchor_alarm_id is omitted, uses section.anchor_alarm_id or the latest
        alarm in the section (e.g. 'Gravy and Serve').
        """
        sec = self.sections.get(section_id)
        if not sec:
            raise KeyError(f"Section not found: {section_id}")

        section_alarms = sorted(
            (a for a in self.alarms.values() if a.section_id == section_id),
            key=lambda a: (time_to_minutes(a.time), a.name.lower()),
        )
        if not section_alarms:
            raise ValueError("Section has no alarms to shift")

        chosen_id = anchor_alarm_id or sec.anchor_alarm_id
        anchor = (
            self.alarms.get(chosen_id)
            if chosen_id and chosen_id in self.alarms and self.alarms[chosen_id].section_id == section_id
            else section_alarms[-1]
        )
        assert anchor is not None

        norm_target = normalize_time_str(target_time)
        old_mins = time_to_minutes(anchor.time)
        new_mins = time_to_minutes(norm_target)
        delta = new_mins - old_mins

        # Keep delta in [-720, +720] for intuitive shortest-path shifting
        if delta > 720:
            delta -= 1440
        elif delta < -720:
            delta += 1440

        shifted = await self.async_shift_section(section_id, delta)
        if anchor_alarm_id and sec.anchor_alarm_id != anchor.id:
            sec.anchor_alarm_id = anchor.id
            await self.async_save()

        return {
            "section_id": section_id,
            "anchor_alarm_id": anchor.id,
            "anchor_alarm_name": anchor.name,
            "target_time": norm_target,
            "delta_minutes": delta,
            "shifted_count": shifted,
        }

    # ------------------------------------------------------------------
    # Alarm CRUD
    # ------------------------------------------------------------------

    async def async_create_alarm(
        self,
        section_id: str,
        name: str,
        time: str,
        enabled: bool = False,
        days: list[int] | None = None,
        channel_ids: list[str] | None = None,
        custom_message: str = "",
        snooze_minutes: int | None = None,
        expose_entity: bool = False,
        notes: str = "",
        icon: str = "",
        alarm_id: str | None = None,
    ) -> Alarm:
        """Create and persist a new alarm."""
        if section_id not in self.sections:
            raise KeyError(f"Section not found: {section_id}")
        clean_name = to_title_case(name)
        if not clean_name:
            raise ValueError("Alarm name cannot be empty")
        aid = alarm_id or new_id("alm")
        filtered_channels = (
            [str(c) for c in channel_ids if str(c) in self.channels]
            if channel_ids is not None
            else None
        )
        alarm = Alarm(
            id=aid,
            section_id=section_id,
            name=clean_name,
            time=normalize_time_str(time),
            enabled=bool(enabled),
            days=normalize_days(days),
            channel_ids=filtered_channels,
            custom_message=to_title_case(custom_message),
            snooze_minutes=snooze_minutes,
            expose_entity=bool(expose_entity),
            notes=notes.strip(),
            icon=icon.strip(),
        )
        self.alarms[alarm.id] = alarm
        await self.async_save()
        return alarm

    async def async_update_alarm(self, alarm_id: str, **updates: Any) -> Alarm:
        """Update an existing alarm."""
        alarm = self.alarms.get(alarm_id)
        if not alarm:
            raise KeyError(f"Alarm not found: {alarm_id}")

        if "section_id" in updates:
            new_sec = str(updates["section_id"])
            if new_sec not in self.sections:
                raise KeyError(f"Section not found: {new_sec}")
            old_sec = self.sections.get(alarm.section_id)
            if old_sec and old_sec.anchor_alarm_id == alarm.id and new_sec != alarm.section_id:
                old_sec.anchor_alarm_id = None
            alarm.section_id = new_sec
        if "name" in updates:
            clean_name = to_title_case(str(updates["name"]))
            if not clean_name:
                raise ValueError("Alarm name cannot be empty")
            alarm.name = clean_name
        if "time" in updates:
            alarm.time = normalize_time_str(str(updates["time"]))
        if "enabled" in updates:
            alarm.enabled = bool(updates["enabled"])
        if "days" in updates:
            alarm.days = normalize_days(updates["days"])
        if "channel_ids" in updates:
            raw_cids = updates["channel_ids"]
            alarm.channel_ids = (
                [str(c) for c in raw_cids if str(c) in self.channels]
                if raw_cids is not None
                else None
            )
        if "custom_message" in updates:
            alarm.custom_message = to_title_case(str(updates["custom_message"]))
        if "snooze_minutes" in updates:
            val = updates["snooze_minutes"]
            alarm.snooze_minutes = max(1, int(val)) if val not in (None, "") else None
        if "expose_entity" in updates:
            alarm.expose_entity = bool(updates["expose_entity"])
        if "notes" in updates:
            alarm.notes = str(updates["notes"]).strip()
        if "icon" in updates:
            alarm.icon = str(updates["icon"]).strip()

        await self.async_save()
        return alarm

    async def async_delete_alarm(self, alarm_id: str) -> None:
        """Delete an alarm."""
        alarm = self.alarms.pop(alarm_id, None)
        if alarm is None:
            raise KeyError(f"Alarm not found: {alarm_id}")
        sec = self.sections.get(alarm.section_id)
        if sec and sec.anchor_alarm_id == alarm_id:
            sec.anchor_alarm_id = None
        await self.async_save()

    async def async_set_alarm_enabled(self, alarm_id: str, enabled: bool) -> Alarm:
        """Arm or disarm a single alarm."""
        return await self.async_update_alarm(alarm_id, enabled=enabled)

    # ------------------------------------------------------------------
    # Notification Channel CRUD
    # ------------------------------------------------------------------

    async def async_create_channel(
        self,
        name: str,
        channel_type: str,
        config: dict[str, Any],
        enabled: bool = True,
        is_default: bool = True,
        show_quick_toggle: bool = False,
        icon: str = "mdi:bell-ring",
        channel_id: str | None = None,
    ) -> NotificationChannel:
        """Create and persist a notification channel."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Channel name cannot be empty")
        cid = channel_id or new_id("ch")
        ch = NotificationChannel(
            id=cid,
            name=clean_name,
            type=channel_type,
            enabled=bool(enabled),
            is_default=bool(is_default),
            show_quick_toggle=bool(show_quick_toggle),
            icon=icon.strip() or "mdi:bell-ring",
            config=dict(config or {}),
        )
        self.channels[ch.id] = ch
        await self.async_save()
        return ch

    async def async_update_channel(
        self,
        channel_id: str,
        **updates: Any,
    ) -> NotificationChannel:
        """Update an existing notification channel."""
        ch = self.channels.get(channel_id)
        if not ch:
            raise KeyError(f"Channel not found: {channel_id}")

        if "name" in updates:
            clean_name = str(updates["name"]).strip()
            if not clean_name:
                raise ValueError("Channel name cannot be empty")
            ch.name = clean_name
        if "type" in updates:
            ch.type = str(updates["type"])
        if "enabled" in updates:
            ch.enabled = bool(updates["enabled"])
        if "is_default" in updates:
            ch.is_default = bool(updates["is_default"])
        if "show_quick_toggle" in updates:
            ch.show_quick_toggle = bool(updates["show_quick_toggle"])
        if "icon" in updates:
            ch.icon = str(updates["icon"]).strip() or "mdi:bell-ring"
        if "config" in updates and isinstance(updates["config"], dict):
            ch.config = dict(updates["config"])

        await self.async_save()
        return ch

    async def async_delete_channel(self, channel_id: str) -> None:
        """Delete a notification channel and clean references."""
        if channel_id not in self.channels:
            raise KeyError(f"Channel not found: {channel_id}")
        del self.channels[channel_id]
        for sec in self.sections.values():
            if channel_id in sec.channel_ids:
                sec.channel_ids = [c for c in sec.channel_ids if c != channel_id]
        for alarm in self.alarms.values():
            if alarm.channel_ids is not None and channel_id in alarm.channel_ids:
                alarm.channel_ids = [c for c in alarm.channel_ids if c != channel_id]
        await self.async_save()

    # ------------------------------------------------------------------
    # Quick Timers & Snoozed Alarms
    # ------------------------------------------------------------------

    async def async_add_quick_timer(self, timer: QuickTimer) -> QuickTimer:
        """Persist a new quick timer."""
        self.quick_timers[timer.id] = timer
        await self.async_save()
        return timer

    async def async_remove_quick_timer(self, timer_id: str) -> QuickTimer | None:
        """Remove a quick timer."""
        qt = self.quick_timers.pop(timer_id, None)
        if qt is not None:
            await self.async_save()
        return qt

    async def async_add_snoozed_alarm(self, snoozed: SnoozedAlarm) -> SnoozedAlarm:
        """Persist a snoozed alarm."""
        self.snoozed_alarms[snoozed.id] = snoozed
        await self.async_save()
        return snoozed

    async def async_remove_snoozed_alarm(self, snooze_id: str) -> SnoozedAlarm | None:
        """Remove a snoozed alarm."""
        sn = self.snoozed_alarms.pop(snooze_id, None)
        if sn is not None:
            await self.async_save()
        return sn

    async def async_update_settings(self, **updates: Any) -> dict[str, Any]:
        """Update global settings."""
        if "time_format" in updates:
            self.settings["time_format"] = (
                "24h" if updates["time_format"] == "24h" else "12h"
            )
        if "default_snooze_minutes" in updates:
            self.settings["default_snooze_minutes"] = max(
                1, min(120, int(updates["default_snooze_minutes"]))
            )
        if "include_quick_timers_in_next_alarm" in updates:
            self.settings["include_quick_timers_in_next_alarm"] = bool(
                updates["include_quick_timers_in_next_alarm"]
            )
        if "quick_timer_presets" in updates and isinstance(
            updates["quick_timer_presets"], list
        ):
            cleaned = sorted(
                {max(5, int(v)) for v in updates["quick_timer_presets"] if int(v) >= 5}
            )
            if cleaned:
                self.quick_timer_presets = cleaned
        await self.async_save()
        return dict(self.settings)

    # ------------------------------------------------------------------
    # Legacy Home Assistant Helper Importers
    # ------------------------------------------------------------------

    async def async_import_legacy_sunday_lunch(self) -> dict[str, Any]:
        """One-click import of existing Sunday Lunch input_datetime/input_boolean helpers & notify targets."""
        imported_channels: list[str] = []
        imported_sections: list[str] = []
        imported_alarms = 0

        # 1. Detect and create notification channels if not already created
        existing_names = {c.name.lower() for c in self.channels.values()}

        # Discover individual Alexa announce entities (explicitly excluding notify.everywhere_announce)
        alexa_entities = sorted(
            st.entity_id
            for st in self.hass.states.async_all("notify")
            if st.entity_id not in EXCLUDED_NOTIFY_ENTITIES
            and st.entity_id.endswith("_announce")
        )
        if (
            (alexa_entities or self.hass.states.get("notify.everywhere_announce") is not None)
            and "alexa announce" not in existing_names
        ):
            ch = await self.async_create_channel(
                name="Alexa Announce",
                channel_type=CHANNEL_TYPE_NOTIFY_ENTITY,
                enabled=True,
                is_default=True,
                show_quick_toggle=True,
                icon="mdi:bullhorn",
                config={
                    "entity_ids": alexa_entities,
                    "message_template": "Alert: {name}",
                },
            )
            imported_channels.append(ch.name)

        notify_services = self.hass.services.async_services().get("notify", {})
        existing_mobile_services = {
            str(c.config.get("service", "")).removeprefix("notify.")
            for c in self.channels.values()
            if c.type == CHANNEL_TYPE_MOBILE_APP
        }

        for srv_name in sorted(notify_services.keys()):
            if not srv_name.startswith("mobile_app_"):
                continue
            if srv_name in existing_mobile_services:
                continue
            raw_label = srv_name.removeprefix("mobile_app_").replace("_", " ")
            friendly_label = to_title_case(raw_label) or srv_name
            if friendly_label.lower() in existing_names:
                continue
            ch = await self.async_create_channel(
                name=friendly_label,
                channel_type=CHANNEL_TYPE_MOBILE_APP,
                enabled=True,
                is_default=True,
                show_quick_toggle=True,
                icon="mdi:cellphone-sound",
                config={
                    "service": srv_name,
                    "title_template": "🍳 {section}",
                    "message_template": "{name}",
                    "repeating": True,
                    "repeat_count": 20,
                    "repeat_interval": 5,
                    "android_alarm_stream": True,
                    "ios_critical": False,
                    "include_snooze": True,
                },
            )
            existing_names.add(ch.name.lower())
            imported_channels.append(ch.name)

        # 2. Import Sunday Lunch + Extra Sunday Lunch sections from live HA helpers
        groups = [
            (
                "Sunday Lunch",
                "mdi:silverware-fork-knife",
                "#f59e0b",
                LEGACY_SUNDAY_LUNCH_IDS,
                "gravy_and_serve",
            ),
            (
                "Extra Sunday Lunch",
                "mdi:pot-steam",
                "#ef4444",
                LEGACY_EXTRA_SUNDAY_LUNCH_IDS,
                None,
            ),
        ]

        default_fallback_minutes = 11 * 60  # 11:00 if a helper isn't present in HA
        for sec_name, sec_icon, sec_color, items, anchor_slug in groups:
            sec = await self.async_create_section(
                name=sec_name,
                icon=sec_icon,
                color=sec_color,
            )
            imported_sections.append(sec.name)
            anchor_alarm_id: str | None = None

            for idx, (slug, fallback_label) in enumerate(items):
                dt_state = self.hass.states.get(f"input_datetime.{slug}")
                bool_state = self.hass.states.get(f"input_boolean.{slug}")

                label = fallback_label
                time_val = shift_time_str("11:00", idx * 15)
                enabled = False

                if dt_state is not None:
                    friendly = dt_state.attributes.get("friendly_name")
                    if friendly:
                        label = str(friendly)
                    if dt_state.state not in ("unknown", "unavailable", ""):
                        try:
                            # Handle datetime or time strings gracefully
                            raw_t = dt_state.state.split(" ")[-1]
                            time_val = normalize_time_str(raw_t)
                        except ValueError:
                            pass
                if bool_state is not None:
                    enabled = bool_state.state == "on"

                alarm = await self.async_create_alarm(
                    section_id=sec.id,
                    name=label,
                    time=time_val,
                    enabled=enabled,
                )
                imported_alarms += 1
                if anchor_slug and slug == anchor_slug:
                    anchor_alarm_id = alarm.id

            if anchor_alarm_id:
                await self.async_update_section(sec.id, anchor_alarm_id=anchor_alarm_id)

        _ = default_fallback_minutes
        return {
            "imported_sections": imported_sections,
            "imported_alarms": imported_alarms,
            "imported_channels": imported_channels,
        }

    async def async_import_input_datetimes(
        self,
        section_id: str,
        entity_ids: list[str],
    ) -> int:
        """Import arbitrary Home Assistant input_datetime.* helpers into a section."""
        if section_id not in self.sections:
            raise KeyError(f"Section not found: {section_id}")
        count = 0
        for eid in entity_ids:
            if not eid.startswith("input_datetime."):
                continue
            dt_state = self.hass.states.get(eid)
            if dt_state is None or dt_state.state in ("unknown", "unavailable", ""):
                continue
            slug = eid.split(".", 1)[1]
            bool_state = self.hass.states.get(f"input_boolean.{slug}")
            raw_t = dt_state.state.split(" ")[-1]
            try:
                norm_t = normalize_time_str(raw_t)
            except ValueError:
                continue
            label = str(dt_state.attributes.get("friendly_name") or slug.replace("_", " ").title())
            enabled = bool_state.state == "on" if bool_state else False
            await self.async_create_alarm(
                section_id=section_id,
                name=label,
                time=norm_t,
                enabled=enabled,
            )
            count += 1
        return count

    def get_utc_now_iso(self) -> str:
        """Return current UTC ISO string."""
        return dt_util.utcnow().isoformat()
