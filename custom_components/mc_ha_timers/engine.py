"""Alarm scheduler, countdown timers, and notification engine for MC Timers & Alarms."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_time_change,
)
from homeassistant.util import dt as dt_util

from .const import (
    ACTION_PREFIX_SNOOZE,
    ACTION_PREFIX_STOP,
    CHANNEL_TYPE_CUSTOM_ACTION,
    CHANNEL_TYPE_MOBILE_APP,
    CHANNEL_TYPE_NOTIFY_ENTITY,
    CHANNEL_TYPE_TTS,
    EVENT_ALARM_SNOOZED,
    EVENT_ALARM_STOPPED,
    EVENT_ALARM_TRIGGERED,
    EXCLUDED_NOTIFY_ENTITIES,
    SIGNAL_SECTIONS_UPDATED,
    SIGNAL_STATE_UPDATED,
    SIGNAL_SWITCHES_UPDATED,
)
from .models import (
    Alarm,
    NotificationChannel,
    QuickTimer,
    RingingAlarm,
    SnoozedAlarm,
    compute_next_alarm_datetime,
    format_datetime_display,
    format_duration_short,
    format_time_display,
    new_id,
    to_title_case,
)
from .storage import TimersStorage

_LOGGER = logging.getLogger(__name__)


class _SafeFormatDict(dict[str, Any]):
    """Safe format_map dict that leaves unknown placeholders intact."""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def render_message_template(template: str, context: dict[str, Any]) -> str:
    """Safely render '{name}', '{section}', '{time}', '{message}' placeholders."""
    if not template:
        return ""
    try:
        return template.format_map(_SafeFormatDict(context))
    except Exception:  # noqa: BLE001
        return template


def _render_recursive(value: Any, context: dict[str, Any]) -> Any:
    """Recursively render string templates inside dicts/lists for custom actions."""
    if isinstance(value, str):
        return render_message_template(value, context)
    if isinstance(value, list):
        return [_render_recursive(item, context) for item in value]
    if isinstance(value, dict):
        return {k: _render_recursive(v, context) for k, v in value.items()}
    return value


def _normalize_mobile_service(service_name: str) -> str:
    """Normalize 'notify.mobile_app_x' or 'mobile_app_x' to 'mobile_app_x'."""
    cleaned = service_name.strip()
    if cleaned.startswith("notify."):
        return cleaned.split(".", 1)[1]
    return cleaned


class TimersEngine:
    """Core runtime engine coordinating alarms, timers, ringing, and notifications."""

    def __init__(
        self,
        hass: HomeAssistant,
        storage: TimersStorage,
        about_info: dict[str, Any] | None = None,
    ) -> None:
        self.hass = hass
        self.storage = storage
        self.about_info: dict[str, Any] = dict(
            about_info
            or {
                "name": "MC Timers & Alarms",
                "version": "unknown",
                "documentation": "",
                "issue_tracker": "",
            }
        )

        self.ringing_alarms: dict[str, RingingAlarm] = {}
        self._ring_tasks: dict[str, asyncio.Task[None]] = {}
        self._ring_stop_events: dict[str, asyncio.Event] = {}

        self._minute_unsub: CALLBACK_TYPE | None = None
        self._mobile_action_unsub: CALLBACK_TYPE | None = None
        self._mobile_cleared_unsub: CALLBACK_TYPE | None = None
        self._timer_unsubs: dict[str, CALLBACK_TYPE] = {}
        self._snooze_unsubs: dict[str, CALLBACK_TYPE] = {}
        self._last_fired_minute: dict[str, str] = {}

        self._ws_listeners: set[Callable[[], None]] = set()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def async_start(self) -> None:
        """Start background listeners and restore active timers/snoozes."""
        self._minute_unsub = async_track_time_change(
            self.hass,
            self._async_on_minute_tick,
            second=0,
        )
        self._mobile_action_unsub = self.hass.bus.async_listen(
            "mobile_app_notification_action",
            self._async_on_mobile_action,
        )
        self._mobile_cleared_unsub = self.hass.bus.async_listen(
            "mobile_app_notification_cleared",
            self._async_on_mobile_cleared,
        )

        # Restore persisted quick timers & snoozed alarms
        now_utc = dt_util.utcnow()
        expired_grace = timedelta(minutes=5)

        for qt in list(self.storage.quick_timers.values()):
            if qt.paused or not qt.finishes_at:
                continue
            target = dt_util.parse_datetime(qt.finishes_at)
            if target is None:
                await self.storage.async_remove_quick_timer(qt.id)
                continue
            target_utc = dt_util.as_utc(target)
            if target_utc <= now_utc:
                if now_utc - target_utc <= expired_grace:
                    self.hass.async_create_task(self._async_fire_quick_timer(qt.id))
                else:
                    await self.storage.async_remove_quick_timer(qt.id)
            else:
                self._schedule_quick_timer(qt.id, target_utc)

        for sn in list(self.storage.snoozed_alarms.values()):
            target = dt_util.parse_datetime(sn.fires_at)
            if target is None:
                await self.storage.async_remove_snoozed_alarm(sn.id)
                continue
            target_utc = dt_util.as_utc(target)
            if target_utc <= now_utc:
                if now_utc - target_utc <= expired_grace:
                    self.hass.async_create_task(self._async_fire_snoozed_alarm(sn.id))
                else:
                    await self.storage.async_remove_snoozed_alarm(sn.id)
            else:
                self._schedule_snoozed_alarm(sn.id, target_utc)

        self.notify_update()

    async def async_stop(self) -> None:
        """Tear down all listeners and cancel running tasks."""
        if self._minute_unsub:
            self._minute_unsub()
            self._minute_unsub = None
        if self._mobile_action_unsub:
            self._mobile_action_unsub()
            self._mobile_action_unsub = None
        if self._mobile_cleared_unsub:
            self._mobile_cleared_unsub()
            self._mobile_cleared_unsub = None

        for unsub in self._timer_unsubs.values():
            unsub()
        self._timer_unsubs.clear()

        for unsub in self._snooze_unsubs.values():
            unsub()
        self._snooze_unsubs.clear()

        for ev in self._ring_stop_events.values():
            ev.set()
        for task in list(self._ring_tasks.values()):
            task.cancel()
        self._ring_tasks.clear()
        self._ring_stop_events.clear()
        self.ringing_alarms.clear()

    # ------------------------------------------------------------------
    # Update Subscriptions
    # ------------------------------------------------------------------

    @callback
    def add_ws_listener(self, cb: Callable[[], None]) -> CALLBACK_TYPE:
        """Register a WebSocket subscriber callback."""
        self._ws_listeners.add(cb)

        @callback
        def _remove() -> None:
            self._ws_listeners.discard(cb)

        return _remove

    @callback
    def notify_update(
        self,
        *,
        sections_changed: bool = False,
        switches_changed: bool = False,
    ) -> None:
        """Broadcast state updates to HA entities and frontend WebSocket subscribers."""
        async_dispatcher_send(self.hass, SIGNAL_STATE_UPDATED)
        if sections_changed:
            async_dispatcher_send(self.hass, SIGNAL_SECTIONS_UPDATED)
        if switches_changed:
            async_dispatcher_send(self.hass, SIGNAL_SWITCHES_UPDATED)
        for listener in list(self._ws_listeners):
            try:
                listener()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("WebSocket listener callback error: %s", err)

    def get_full_state(self) -> dict[str, Any]:
        """Serialize complete engine + storage snapshot for frontend."""
        ringing = [r.to_dict() for r in self.ringing_alarms.values()]
        data = self.storage.serialize_full_state(ringing)
        data["next_alarm"] = self.get_next_alarm_info()
        data["next_quick_timer"] = self.get_next_quick_timer_info()
        data["about"] = dict(self.about_info)
        return data

    # ------------------------------------------------------------------
    # Clock Alarm Scheduler
    # ------------------------------------------------------------------

    async def _async_on_minute_tick(self, now: datetime) -> None:
        """Check every armed clock alarm at the start of each minute."""
        now_local = dt_util.as_local(now)
        current_hhmm = f"{now_local.hour:02d}:{now_local.minute:02d}"
        current_weekday = now_local.weekday()
        minute_key = now_local.strftime("%Y-%m-%d %H:%M")

        due_alarms: list[Alarm] = []
        for alarm in list(self.storage.alarms.values()):
            if not alarm.enabled:
                continue
            if alarm.time != current_hhmm:
                continue
            if alarm.days and current_weekday not in alarm.days:
                continue
            if self._last_fired_minute.get(alarm.id) == minute_key:
                continue
            self._last_fired_minute[alarm.id] = minute_key
            due_alarms.append(alarm)

        if not due_alarms:
            return

        disarmed_any = False
        for alarm in due_alarms:
            # One-shot alarms auto-disarm on trigger
            if not alarm.days:
                alarm.enabled = False
                disarmed_any = True

        if disarmed_any:
            await self.storage.async_save()

        self.notify_update()

        for alarm in due_alarms:
            self.hass.async_create_task(self._async_trigger_alarm(alarm))

    async def _async_trigger_alarm(self, alarm: Alarm) -> None:
        """Trigger a clock alarm."""
        section = self.storage.sections.get(alarm.section_id)
        section_name = section.name if section else "Alarms"
        channel_ids = self.storage.resolve_channel_ids_for_alarm(alarm)
        snooze_mins = self.storage.resolve_snooze_minutes(alarm)

        await self._async_fire_alert(
            source_kind="alarm",
            source_id=alarm.id,
            name=alarm.name,
            section_id=alarm.section_id,
            section_name=section_name,
            time_display=format_time_display(alarm.time, self.storage.time_format),
            channel_ids=channel_ids,
            custom_message=alarm.custom_message,
            snooze_minutes=snooze_mins,
        )

    # ------------------------------------------------------------------
    # Quick Timers
    # ------------------------------------------------------------------

    def _schedule_quick_timer(self, timer_id: str, target_utc: datetime) -> None:
        """Register point-in-time callback for a quick timer."""
        old = self._timer_unsubs.pop(timer_id, None)
        if old:
            old()

        @callback
        def _on_timer_done(_now: datetime) -> None:
            self._timer_unsubs.pop(timer_id, None)
            self.hass.async_create_task(self._async_fire_quick_timer(timer_id))

        self._timer_unsubs[timer_id] = async_track_point_in_utc_time(
            self.hass,
            _on_timer_done,
            target_utc,
        )

    async def async_start_quick_timer(
        self,
        duration_seconds: int,
        label: str = "",
        channel_ids: list[str] | None = None,
    ) -> QuickTimer:
        """Start a new countdown quick timer."""
        secs = max(1, int(duration_seconds))
        now_utc = dt_util.utcnow()
        finishes_utc = now_utc + timedelta(seconds=secs)
        clean_label = to_title_case(label) or f"{format_duration_short(secs)} Timer"

        resolved_channels: list[str] | None = (
            [c for c in channel_ids if c in self.storage.channels]
            if channel_ids is not None
            else None
        )

        qt = QuickTimer(
            id=new_id("qt"),
            label=clean_label,
            duration_seconds=secs,
            remaining_seconds=secs,
            finishes_at=finishes_utc.isoformat(),
            paused=False,
            channel_ids=resolved_channels,
            created_at=now_utc.isoformat(),
        )
        await self.storage.async_add_quick_timer(qt)
        self._schedule_quick_timer(qt.id, finishes_utc)
        self.notify_update()
        return qt

    async def async_pause_quick_timer(self, timer_id: str) -> QuickTimer:
        """Pause a running quick timer."""
        qt = self.storage.quick_timers.get(timer_id)
        if not qt:
            raise KeyError(f"Quick timer not found: {timer_id}")
        if qt.paused:
            return qt

        old = self._timer_unsubs.pop(timer_id, None)
        if old:
            old()

        remaining = qt.remaining_seconds
        if qt.finishes_at:
            target = dt_util.parse_datetime(qt.finishes_at)
            if target is not None:
                diff = (dt_util.as_utc(target) - dt_util.utcnow()).total_seconds()
                remaining = max(1, int(round(diff)))

        qt.remaining_seconds = remaining
        qt.finishes_at = None
        qt.paused = True
        await self.storage.async_save()
        self.notify_update()
        return qt

    async def async_resume_quick_timer(self, timer_id: str) -> QuickTimer:
        """Resume a paused quick timer."""
        qt = self.storage.quick_timers.get(timer_id)
        if not qt:
            raise KeyError(f"Quick timer not found: {timer_id}")
        if not qt.paused:
            return qt

        rem = max(1, qt.remaining_seconds)
        finishes_utc = dt_util.utcnow() + timedelta(seconds=rem)
        qt.finishes_at = finishes_utc.isoformat()
        qt.paused = False
        await self.storage.async_save()
        self._schedule_quick_timer(qt.id, finishes_utc)
        self.notify_update()
        return qt

    async def async_adjust_quick_timer(
        self,
        timer_id: str,
        delta_seconds: int,
    ) -> QuickTimer:
        """Add or subtract seconds from a running or paused quick timer."""
        qt = self.storage.quick_timers.get(timer_id)
        if not qt:
            raise KeyError(f"Quick timer not found: {timer_id}")
        delta = int(delta_seconds)

        if qt.paused:
            qt.remaining_seconds = max(5, qt.remaining_seconds + delta)
            qt.duration_seconds = max(qt.duration_seconds, qt.remaining_seconds)
            await self.storage.async_save()
            self.notify_update()
            return qt

        now_utc = dt_util.utcnow()
        target = dt_util.parse_datetime(qt.finishes_at) if qt.finishes_at else None
        base_utc = dt_util.as_utc(target) if target else now_utc
        new_finish = base_utc + timedelta(seconds=delta)
        if new_finish <= now_utc + timedelta(seconds=1):
            new_finish = now_utc + timedelta(seconds=2)

        rem = max(1, int(round((new_finish - now_utc).total_seconds())))
        qt.remaining_seconds = rem
        qt.duration_seconds = max(qt.duration_seconds, rem)
        qt.finishes_at = new_finish.isoformat()
        await self.storage.async_save()
        self._schedule_quick_timer(qt.id, new_finish)
        self.notify_update()
        return qt

    async def async_cancel_quick_timer(self, timer_id: str) -> None:
        """Cancel and remove a quick timer."""
        old = self._timer_unsubs.pop(timer_id, None)
        if old:
            old()
        await self.storage.async_remove_quick_timer(timer_id)
        self.notify_update()

    async def _async_fire_quick_timer(self, timer_id: str) -> None:
        """Fire a completed quick timer."""
        qt = await self.storage.async_remove_quick_timer(timer_id)
        if not qt:
            return
        self.notify_update()

        now_local = dt_util.now()
        explicit = qt.channel_ids is not None
        channel_ids = (
            qt.channel_ids
            if qt.channel_ids is not None
            else self.storage.get_default_channel_ids()
        )
        await self._async_fire_alert(
            source_kind="timer",
            source_id=qt.id,
            name=qt.label,
            section_id=None,
            section_name="Quick Timer",
            time_display=format_datetime_display(now_local, self.storage.time_format),
            channel_ids=channel_ids,
            custom_message="",
            snooze_minutes=self.storage.resolve_snooze_minutes(None),
            ignore_disabled=explicit,
        )

    # ------------------------------------------------------------------
    # Snooze Scheduling
    # ------------------------------------------------------------------

    def _schedule_snoozed_alarm(self, snooze_id: str, target_utc: datetime) -> None:
        """Schedule callback for a snoozed alarm."""
        old = self._snooze_unsubs.pop(snooze_id, None)
        if old:
            old()

        @callback
        def _on_snooze_due(_now: datetime) -> None:
            self._snooze_unsubs.pop(snooze_id, None)
            self.hass.async_create_task(self._async_fire_snoozed_alarm(snooze_id))

        self._snooze_unsubs[snooze_id] = async_track_point_in_utc_time(
            self.hass,
            _on_snooze_due,
            target_utc,
        )

    async def async_cancel_snoozed_alarm(self, snooze_id: str) -> None:
        """Cancel a pending snoozed alarm."""
        old = self._snooze_unsubs.pop(snooze_id, None)
        if old:
            old()
        await self.storage.async_remove_snoozed_alarm(snooze_id)
        self.notify_update()

    async def _async_fire_snoozed_alarm(self, snooze_id: str) -> None:
        """Re-trigger an alarm after snooze expires."""
        sn = await self.storage.async_remove_snoozed_alarm(snooze_id)
        if not sn:
            return
        self.notify_update()

        now_local = dt_util.now()
        await self._async_fire_alert(
            source_kind="snooze",
            source_id=sn.source_id,
            name=sn.name,
            section_id=sn.section_id,
            section_name=sn.section_name,
            time_display=format_datetime_display(now_local, self.storage.time_format),
            channel_ids=sn.channel_ids,
            custom_message=sn.custom_message,
            snooze_minutes=sn.snooze_minutes,
        )

    # ------------------------------------------------------------------
    # Alert Dispatch & Ringing Loop
    # ------------------------------------------------------------------

    async def async_test_channel(self, channel_id: str) -> None:
        """Send a test alert to a single notification channel."""
        ch = self.storage.channels.get(channel_id)
        if not ch:
            raise KeyError(f"Channel not found: {channel_id}")
        now_local = dt_util.now()
        await self._async_fire_alert(
            source_kind="test",
            source_id=channel_id,
            name=f"Test Alert ({ch.name})",
            section_id=None,
            section_name="Test",
            time_display=format_datetime_display(now_local, self.storage.time_format),
            channel_ids=[channel_id],
            custom_message="",
            snooze_minutes=self.storage.resolve_snooze_minutes(None),
            ignore_disabled=True,
        )

    async def async_test_alarm(self, alarm_id: str) -> None:
        """Manually trigger an alarm immediately for testing (without disarming)."""
        alarm = self.storage.alarms.get(alarm_id)
        if not alarm:
            raise KeyError(f"Alarm not found: {alarm_id}")
        await self._async_trigger_alarm(alarm)

    async def _async_fire_alert(
        self,
        *,
        source_kind: str,
        source_id: str,
        name: str,
        section_id: str | None,
        section_name: str,
        time_display: str,
        channel_ids: list[str],
        custom_message: str,
        snooze_minutes: int,
        ignore_disabled: bool = False,
    ) -> None:
        """Execute notifications and start repeating ring loop if configured."""
        context = {
            "name": name,
            "section": section_name,
            "time": time_display,
            "message": custom_message or name,
            "alarm_id": source_id,
            "kind": source_kind,
        }

        self.hass.bus.async_fire(
            EVENT_ALARM_TRIGGERED,
            {
                "source_kind": source_kind,
                "source_id": source_id,
                "name": name,
                "section_id": section_id,
                "section_name": section_name,
                "time": time_display,
                "message": context["message"],
            },
        )

        active_channels: list[NotificationChannel] = []
        for cid in channel_ids:
            ch = self.storage.channels.get(cid)
            if ch and (ch.enabled or ignore_disabled):
                active_channels.append(ch)

        repeating_mobile: list[NotificationChannel] = []
        one_shot_channels: list[NotificationChannel] = []

        for ch in active_channels:
            if ch.type == CHANNEL_TYPE_MOBILE_APP and ch.config.get("repeating", True):
                repeating_mobile.append(ch)
            else:
                one_shot_channels.append(ch)

        # Fire all immediate channels
        for ch in one_shot_channels:
            await self._async_send_single_channel(ch, context, ring_id=None, snooze_minutes=snooze_minutes)

        # Start repeating mobile alarm loop if any repeating channels are active
        if repeating_mobile:
            ring_id = new_id("ring")
            ringing = RingingAlarm(
                ring_id=ring_id,
                source_kind=source_kind,
                source_id=source_id,
                name=name,
                section_id=section_id,
                section_name=section_name,
                started_at=dt_util.utcnow().isoformat(),
                channel_ids=channel_ids,
                notified_mobile_services=[],
                custom_message=custom_message,
                snooze_minutes=snooze_minutes,
            )
            stop_event = asyncio.Event()
            self.ringing_alarms[ring_id] = ringing
            self._ring_stop_events[ring_id] = stop_event
            self.notify_update()

            task = self.hass.async_create_task(
                self._async_ring_loop(
                    ringing,
                    repeating_mobile,
                    context,
                    stop_event,
                    ignore_disabled=ignore_disabled,
                )
            )
            self._ring_tasks[ring_id] = task

    def _is_notify_entity_target(self, service_name: str) -> bool:
        """Return True when target is a notify.* entity without a matching notify.<srv> service."""
        return (
            not self.hass.services.has_service("notify", service_name)
            and self.hass.states.get(f"notify.{service_name}") is not None
        )

    async def _async_ring_loop(
        self,
        ringing: RingingAlarm,
        channels: list[NotificationChannel],
        context: dict[str, Any],
        stop_event: asyncio.Event,
        *,
        ignore_disabled: bool = False,
    ) -> None:
        """Repeat mobile alarm notifications until stopped, snoozed, or max repeats reached."""
        max_repeats = max(
            max(1, int(ch.config.get("repeat_count", 20))) for ch in channels
        )
        interval = max(
            2,
            min(int(ch.config.get("repeat_interval", 5)) for ch in channels),
        )

        try:
            for attempt in range(1, max_repeats + 1):
                if stop_event.is_set():
                    break

                sent_any = False
                for ch in channels:
                    live_ch = self.storage.channels.get(ch.id) or ch
                    if not ignore_disabled and not live_ch.enabled:
                        continue
                    ch_max = max(1, int(live_ch.config.get("repeat_count", 20)))
                    if attempt > ch_max:
                        continue
                    service_name = _normalize_mobile_service(
                        str(live_ch.config.get("service", ""))
                    )
                    if (
                        service_name
                        and not self._is_notify_entity_target(service_name)
                        and service_name not in ringing.notified_mobile_services
                    ):
                        ringing.notified_mobile_services.append(service_name)
                    await self._async_send_single_channel(
                        live_ch,
                        context,
                        ring_id=ringing.ring_id,
                        snooze_minutes=ringing.snooze_minutes,
                    )
                    sent_any = True

                if not sent_any:
                    break

                if attempt < max_repeats:
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=interval)
                        break
                    except TimeoutError:
                        continue
        except asyncio.CancelledError:
            raise
        finally:
            self._ring_tasks.pop(ringing.ring_id, None)
            self._ring_stop_events.pop(ringing.ring_id, None)
            removed = self.ringing_alarms.pop(ringing.ring_id, None)
            if removed is not None:
                await self._async_clear_mobile_notifications(removed)
                self.notify_update()

    async def _async_send_single_channel(
        self,
        channel: NotificationChannel,
        context: dict[str, Any],
        *,
        ring_id: str | None,
        snooze_minutes: int,
    ) -> None:
        """Dispatch an alert to one NotificationChannel."""
        cfg = channel.config
        try:
            if channel.type == CHANNEL_TYPE_NOTIFY_ENTITY:
                raw_ids = cfg.get("entity_ids")
                entity_ids: list[str] = []
                if isinstance(raw_ids, list):
                    for item in raw_ids:
                        eid = str(item).strip()
                        if eid and eid not in EXCLUDED_NOTIFY_ENTITIES and eid not in entity_ids:
                            entity_ids.append(eid)
                elif cfg.get("entity_id"):
                    eid = str(cfg.get("entity_id", "")).strip()
                    if eid and eid not in EXCLUDED_NOTIFY_ENTITIES:
                        entity_ids.append(eid)

                if not entity_ids:
                    return

                msg_tpl = str(cfg.get("message_template", "Alert: {name}"))
                title_tpl = str(cfg.get("title_template", "")).strip()
                service_data: dict[str, Any] = {
                    "message": render_message_template(msg_tpl, context),
                }
                if title_tpl:
                    service_data["title"] = render_message_template(title_tpl, context)

                async def _send_one_entity(target_eid: str) -> None:
                    st = self.hass.states.get(target_eid)
                    if st is not None and st.state == "unavailable":
                        _LOGGER.warning(
                            "Skipping offline notify entity %s for channel '%s'",
                            target_eid,
                            channel.name,
                        )
                        return
                    try:
                        await self.hass.services.async_call(
                            "notify",
                            "send_message",
                            dict(service_data),
                            target={"entity_id": target_eid},
                            blocking=False,
                        )
                    except Exception as entity_err:  # noqa: BLE001
                        _LOGGER.warning(
                            "Failed announcing on %s for channel '%s': %s",
                            target_eid,
                            channel.name,
                            entity_err,
                        )

                await asyncio.gather(
                    *(_send_one_entity(eid) for eid in entity_ids),
                    return_exceptions=True,
                )

            elif channel.type == CHANNEL_TYPE_MOBILE_APP:
                service = _normalize_mobile_service(str(cfg.get("service", "")))
                if not service:
                    return
                title_tpl = str(cfg.get("title_template", "⏰ {section} Alarm"))
                msg_tpl = str(cfg.get("message_template", "{message}"))

                # Modern HA notify.* entity (e.g. notify.galaxy_watch_ultra_98aj)
                if self._is_notify_entity_target(service):
                    entity_id = f"notify.{service}"
                    st = self.hass.states.get(entity_id)
                    if st is not None and st.state == "unavailable":
                        _LOGGER.warning(
                            "Skipping offline notify entity %s for channel '%s'",
                            entity_id,
                            channel.name,
                        )
                        return
                    await self.hass.services.async_call(
                        "notify",
                        "send_message",
                        {
                            "title": render_message_template(title_tpl, context),
                            "message": render_message_template(msg_tpl, context),
                        },
                        target={"entity_id": entity_id},
                        blocking=False,
                    )
                    return

                android_alarm = bool(cfg.get("android_alarm_stream", True))
                persistent = bool(cfg.get("persistent", False))
                ios_critical = bool(cfg.get("ios_critical", False))
                include_snooze = bool(cfg.get("include_snooze", True))

                notif_data: dict[str, Any] = {}
                if ring_id:
                    notif_data["tag"] = f"mc_timer_{ring_id}"
                    actions = [
                        {
                            "action": f"{ACTION_PREFIX_STOP}{ring_id}",
                            "title": "Stop Alarm",
                        }
                    ]
                    if include_snooze:
                        actions.append(
                            {
                                "action": f"{ACTION_PREFIX_SNOOZE}{ring_id}",
                                "title": f"Snooze ({snooze_minutes}m)",
                            }
                        )
                    notif_data["actions"] = actions
                if android_alarm:
                    notif_data.update(
                        {
                            "channel": "alarm_stream",
                            "importance": "high",
                            "ttl": 0,
                            "priority": "high",
                            "sticky": True,
                        }
                    )
                if persistent:
                    notif_data["persistent"] = True
                if ios_critical:
                    notif_data["push"] = {
                        "sound": {
                            "name": "default",
                            "critical": 1,
                            "volume": 1.0,
                        }
                    }

                await self.hass.services.async_call(
                    "notify",
                    service,
                    {
                        "title": render_message_template(title_tpl, context),
                        "message": render_message_template(msg_tpl, context),
                        "data": notif_data,
                    },
                    blocking=False,
                )

            elif channel.type == CHANNEL_TYPE_TTS:
                tts_entity = str(cfg.get("tts_entity_id", "")).strip()
                media_player = str(cfg.get("media_player_entity_id", "")).strip()
                if not tts_entity or not media_player:
                    return
                msg_tpl = str(cfg.get("message_template", "Alert: {name}"))
                tts_data: dict[str, Any] = {
                    "media_player_entity_id": media_player,
                    "message": render_message_template(msg_tpl, context),
                    "cache": bool(cfg.get("cache", True)),
                }
                language = str(cfg.get("language", "")).strip()
                if language:
                    tts_data["language"] = language
                await self.hass.services.async_call(
                    "tts",
                    "speak",
                    tts_data,
                    target={"entity_id": tts_entity},
                    blocking=False,
                )

            elif channel.type == CHANNEL_TYPE_CUSTOM_ACTION:
                full_service = str(cfg.get("service", "")).strip()
                if "." not in full_service:
                    return
                domain, srv = full_service.split(".", 1)
                raw_data = cfg.get("data", {})
                rendered_data = (
                    _render_recursive(raw_data, context)
                    if isinstance(raw_data, dict)
                    else {}
                )
                target = cfg.get("target")
                await self.hass.services.async_call(
                    domain,
                    srv,
                    rendered_data,
                    target=target if isinstance(target, dict) and target else None,
                    blocking=False,
                )
        except Exception as err:  # noqa: BLE001
            _LOGGER.error(
                "Error dispatching notification channel '%s' (%s): %s",
                channel.name,
                channel.type,
                err,
            )

    async def _async_clear_mobile_notifications(self, ringing: RingingAlarm) -> None:
        """Send clear_notification to every mobile device notified for this ringing alarm."""
        tag = f"mc_timer_{ringing.ring_id}"
        for service in list(ringing.notified_mobile_services):
            try:
                await self.hass.services.async_call(
                    "notify",
                    service,
                    {
                        "message": "clear_notification",
                        "data": {"tag": tag},
                    },
                    blocking=False,
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug(
                    "Failed to clear notification on notify.%s: %s", service, err
                )

    # ------------------------------------------------------------------
    # Stop / Snooze Handlers (Mobile Events, UI, Services)
    # ------------------------------------------------------------------

    async def _async_on_mobile_action(self, event: Event) -> None:
        """Handle mobile_app_notification_action events for Stop & Snooze."""
        action = str(event.data.get("action", ""))
        if not action:
            return

        if action.startswith(ACTION_PREFIX_STOP):
            ring_id = action[len(ACTION_PREFIX_STOP) :]
            await self.async_stop_ringing(ring_id)
        elif action.startswith(ACTION_PREFIX_SNOOZE):
            ring_id = action[len(ACTION_PREFIX_SNOOZE) :]
            await self.async_snooze_ringing(ring_id)

    async def _async_on_mobile_cleared(self, event: Event) -> None:
        """Stop a ringing alarm when its notification is swiped away / dismissed on Android or Wear OS."""
        tag = str(event.data.get("tag", ""))
        if not tag.startswith("mc_timer_"):
            return
        ring_id = tag[len("mc_timer_") :]
        ringing = self.ringing_alarms.get(ring_id)
        if not ringing:
            return
        allow_dismiss = any(
            self.storage.channels[cid].config.get("stop_on_dismiss", True)
            for cid in ringing.channel_ids
            if cid in self.storage.channels
            and self.storage.channels[cid].type == CHANNEL_TYPE_MOBILE_APP
        )
        if allow_dismiss:
            await self.async_stop_ringing(ring_id)

    async def async_stop_ringing(self, ring_id: str | None = None) -> int:
        """Stop a specific ringing alarm, or all ringing alarms if ring_id is None."""
        target_ids = (
            [ring_id]
            if ring_id is not None
            else list(self.ringing_alarms.keys())
        )
        stopped = 0
        for rid in target_ids:
            ringing = self.ringing_alarms.pop(rid, None)
            stop_ev = self._ring_stop_events.pop(rid, None)
            if stop_ev:
                stop_ev.set()
            task = self._ring_tasks.pop(rid, None)
            if task and not task.done():
                task.cancel()
            if ringing is not None:
                stopped += 1
                await self._async_clear_mobile_notifications(ringing)
                self.hass.bus.async_fire(
                    EVENT_ALARM_STOPPED,
                    {
                        "ring_id": rid,
                        "source_kind": ringing.source_kind,
                        "source_id": ringing.source_id,
                        "name": ringing.name,
                        "section_id": ringing.section_id,
                    },
                )
        if stopped:
            self.notify_update()
        return stopped

    async def async_snooze_ringing(
        self,
        ring_id: str | None = None,
        minutes: int | None = None,
    ) -> list[SnoozedAlarm]:
        """Stop ringing alarm(s) and reschedule them after snooze minutes."""
        target_ids = (
            [ring_id]
            if ring_id is not None
            else list(self.ringing_alarms.keys())
        )
        created: list[SnoozedAlarm] = []
        for rid in target_ids:
            ringing = self.ringing_alarms.pop(rid, None)
            stop_ev = self._ring_stop_events.pop(rid, None)
            if stop_ev:
                stop_ev.set()
            task = self._ring_tasks.pop(rid, None)
            if task and not task.done():
                task.cancel()
            if ringing is None:
                continue

            await self._async_clear_mobile_notifications(ringing)
            snooze_mins = max(
                1,
                int(minutes) if minutes is not None else ringing.snooze_minutes,
            )
            fires_utc = dt_util.utcnow() + timedelta(minutes=snooze_mins)
            sn = SnoozedAlarm(
                id=new_id("snz"),
                source_kind=ringing.source_kind,
                source_id=ringing.source_id,
                name=ringing.name,
                section_id=ringing.section_id,
                section_name=ringing.section_name,
                channel_ids=list(ringing.channel_ids),
                custom_message=ringing.custom_message,
                snooze_minutes=snooze_mins,
                fires_at=fires_utc.isoformat(),
            )
            await self.storage.async_add_snoozed_alarm(sn)
            self._schedule_snoozed_alarm(sn.id, fires_utc)
            created.append(sn)
            self.hass.bus.async_fire(
                EVENT_ALARM_SNOOZED,
                {
                    "ring_id": rid,
                    "snooze_id": sn.id,
                    "name": sn.name,
                    "snooze_minutes": snooze_mins,
                    "fires_at": sn.fires_at,
                },
            )

        if created:
            self.notify_update()
        return created

    # ------------------------------------------------------------------
    # Next Alarm / Upcoming Queries (for Sensors & Frontend)
    # ------------------------------------------------------------------

    def get_upcoming_entries(
        self,
        *,
        section_id: str | None = None,
        include_quick_timers: bool = True,
        include_snoozes: bool = True,
    ) -> list[dict[str, Any]]:
        """Return all active upcoming alarms/snoozes/timers sorted by next trigger time."""
        now_local = dt_util.now()
        time_fmt = self.storage.time_format
        entries: list[tuple[datetime, dict[str, Any]]] = []

        # Armed clock alarms
        for alarm in self.storage.alarms.values():
            if not alarm.enabled:
                continue
            if section_id is not None and alarm.section_id != section_id:
                continue
            sec = self.storage.sections.get(alarm.section_id)
            sec_name = sec.name if sec else ""
            next_dt = compute_next_alarm_datetime(alarm.time, alarm.days, now_local)
            fmt_time = format_time_display(alarm.time, time_fmt)
            entries.append(
                (
                    next_dt,
                    {
                        "kind": "alarm",
                        "id": alarm.id,
                        "name": alarm.name,
                        "section_id": alarm.section_id,
                        "section_name": sec_name,
                        "time": alarm.time,
                        "formatted_time": fmt_time,
                        "next_trigger": next_dt.isoformat(),
                        "formatted_state": f"{alarm.name} ({fmt_time})",
                        "repeating": bool(alarm.days),
                    },
                )
            )

        # Active snoozed alarms
        if include_snoozes:
            for sn in self.storage.snoozed_alarms.values():
                if section_id is not None and sn.section_id != section_id:
                    continue
                target = dt_util.parse_datetime(sn.fires_at)
                if target is None:
                    continue
                target_local = dt_util.as_local(target)
                fmt_time = format_datetime_display(target_local, time_fmt)
                entries.append(
                    (
                        target_local,
                        {
                            "kind": "snooze",
                            "id": sn.id,
                            "name": f"{sn.name} (Snoozed)",
                            "section_id": sn.section_id,
                            "section_name": sn.section_name,
                            "time": f"{target_local.hour:02d}:{target_local.minute:02d}",
                            "formatted_time": fmt_time,
                            "next_trigger": target_local.isoformat(),
                            "formatted_state": f"{sn.name} ({fmt_time})",
                            "repeating": False,
                        },
                    )
                )

        # Running quick timers (only included in global view)
        if include_quick_timers and section_id is None:
            for qt in self.storage.quick_timers.values():
                if qt.paused or not qt.finishes_at:
                    continue
                target = dt_util.parse_datetime(qt.finishes_at)
                if target is None:
                    continue
                target_local = dt_util.as_local(target)
                fmt_time = format_datetime_display(target_local, time_fmt)
                entries.append(
                    (
                        target_local,
                        {
                            "kind": "timer",
                            "id": qt.id,
                            "name": qt.label,
                            "section_id": None,
                            "section_name": "Quick Timer",
                            "time": f"{target_local.hour:02d}:{target_local.minute:02d}",
                            "formatted_time": fmt_time,
                            "next_trigger": target_local.isoformat(),
                            "formatted_state": f"{qt.label} ({fmt_time})",
                            "repeating": False,
                        },
                    )
                )

        entries.sort(key=lambda pair: (pair[0], pair[1]["name"].lower()))
        return [item for _, item in entries]

    def get_next_alarm_info(
        self,
        section_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Return the single next upcoming alarm (globally or within a section)."""
        include_qt = bool(
            self.storage.settings.get("include_quick_timers_in_next_alarm", True)
        )
        upcoming = self.get_upcoming_entries(
            section_id=section_id,
            include_quick_timers=include_qt,
            include_snoozes=True,
        )
        return upcoming[0] if upcoming else None

    def get_next_quick_timer_info(self) -> dict[str, Any] | None:
        """Return the earliest running quick timer."""
        entries = self.get_upcoming_entries(
            section_id=None,
            include_quick_timers=True,
            include_snoozes=False,
        )
        timers = [e for e in entries if e["kind"] == "timer"]
        return timers[0] if timers else None
