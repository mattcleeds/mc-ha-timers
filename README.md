# MC Timers & Alarms

A full-featured Home Assistant (2026.x) Custom Integration with a native **sidebar GUI panel** for managing grouped alarms (such as morning routines, household schedules, or medication reminders), **quick countdown timers**, **target-time section shifting**, **snooze & repeating mobile alarms**, and **configurable notification channels** — with zero YAML editing required.

---

## Features

- **Native Sidebar Panel**: Opens directly in your Home Assistant sidebar (works on desktop, wall tablets, and mobile companion apps using HA's theme).
- **Organized Alarm Sections**: Create unlimited sections (e.g. *Morning Routine*, *Evening Chores*, *Medication*) with custom icons, accent colors, per-section sort order (Time or Name, Ascending or Descending), and **Arm All / Disarm All** controls.
- **Target-Time & Section Shifting**:
  - Designate an **Anchor Alarm** (e.g. *Leave House*) and set a new target time (e.g. `08:30`) — previews and shifts every alarm in the section together automatically.
  - Or quickly shift an entire section earlier/later by `-60m`, `-30m`, `-15m`, `-5m`, `+5m`, `+15m`, `+30m`, `+60m`, or any custom offset.
- **One-Shot & Repeating Alarms**: Leave repeat days unselected for one-shot alarms that auto-disarm after firing, or pick weekdays for recurring schedules.
- **Quick Countdown Timers**: Selectable presets (`1m`, `3m`, `5m`, `10m`, `15m`, `20m`, `30m`, `45m`, `1h`) or custom `HH:MM:SS` timers with per-timer notification channel selection, an explicit **Start Timer** button, live countdowns, **Pause / Resume**, **+1m / +5m**, and **Cancel**.
- **Configurable Notification Channels**:
  - **Alexa Announce / Notify Entities** (`notify.send_message` dispatched individually to each checked Echo/notify entity in parallel, excluding `notify.everywhere_announce`, so one offline device never stops the others from announcing)
  - **Mobile App Repeating Alarms** (`notify.mobile_app_*` or any `notify.*` entity, with Android `alarm_stream`, high priority, optional repeating alerts, swipe-to-dismiss cancellation on phone & watch, plus **Stop Alarm** and **Snooze** buttons that auto-clear notifications on all devices)
  - **Text-to-Speech (TTS)** (`tts.speak` to any `media_player.*`)
  - **Custom HA Actions** (call any `domain.service` / script / light flash with `{name}`, `{section}`, `{time}`, `{message}` placeholders)
  - Assign default channels globally, override per section, or override per individual alarm — plus one-tap **Quick Toggle** pills at the top of the panel!
- **Helper Importer**: Import existing `input_datetime.*` / `input_boolean.*` helpers from Home Assistant straight into any section without re-typing times.

---

## Installation

### Option 1: Home Assistant Marketplace (Custom Repository)

1. In Home Assistant, open **Settings → Marketplace**, add `https://github.com/mattcleeds/mc-ha-timers` as a custom **Integration** repository, and install **MC Timers & Alarms**.
2. Restart Home Assistant.
3. Go to **Settings → Devices & Services → + Add Integration** and search for **MC Timers & Alarms**.
4. Choose your preferred sidebar title, icon, default snooze duration, and 12h/24h time format.
5. Open **Alarms** from your Home Assistant sidebar!

### Option 2: Manual Install

1. Copy `custom_components/mc_ha_timers` into `/config/custom_components/mc_ha_timers/`.
2. Restart Home Assistant and add **MC Timers & Alarms** under **Settings → Devices & Services**.

---

## Importing Existing HA Helpers

1. Create a section in the **Alarms** sidebar panel.
2. Open the **Settings** tab and click **Import Selected `input_datetime` Helpers...**.
3. Pick your target section and check any existing `input_datetime.*` helpers you want to bring in (matching `input_boolean.*` armed states are detected automatically).

---

## Home Assistant Entities

All entities are grouped under a single **MC Timers** device:

| Entity | Description |
| :--- | :--- |
| `sensor.mc_timers_next_alarm` | Global next upcoming alarm/timer formatted as `Name (11:00 AM)` or `None`. Rich attributes include `alarm_id`, `section_name`, `next_trigger`, and `upcoming`. |
| `sensor.mc_timers_active_alarms` | Total count of armed alarms + running quick timers + snoozed alarms. |
| `sensor.mc_timers_next_quick_timer` | Earliest completing quick timer or `None`. |
| `binary_sensor.mc_timers_alarm_ringing` | `on` while any alarm or timer is actively ringing (attributes list every ringing alarm). |
| `button.mc_timers_stop_alarm` | Press to stop all ringing alarms & clear mobile notifications (ideal for Wear OS / watch tiles and dashboards). |
| `button.mc_timers_snooze_alarm` | Press to snooze all ringing alarms. |
| `sensor.mc_timers_<section>_next_alarm` | Automatically created/removed for each section (e.g. `sensor.mc_timers_morning_routine_next_alarm`). |
| `switch.mc_timers_notify_<channel>` | Automatically created for notification channels with **Quick Toggle** enabled — great for presence automations toggling mobile alerts on/off! |
| `switch.mc_timers_alarm_<alarm>` | Opt-in per-alarm switch created only for alarms where **Expose as HA switch** is checked. |

### Dashboard Badge Example

```yaml
type: entity
entity: sensor.mc_timers_next_alarm
name: Next Alarm
icon: mdi:alarm
show_name: true
show_state: true
show_icon: true
tap_action:
  action: navigate
  navigation_path: /mc-timers
visibility:
  - condition: not
    conditions:
      - condition: state
        entity_id: sensor.mc_timers_next_alarm
        state:
          - "None"
          - unknown
          - unavailable
```

*(Swap `sensor.mc_timers_next_alarm` for `sensor.mc_timers_morning_routine_next_alarm` if you want a badge specific to a single section.)*

---

## Services & Events

### Services
- `mc_ha_timers.arm_section` — Arm all alarms in a section (by name or ID)
- `mc_ha_timers.disarm_section` — Disarm all alarms in a section
- `mc_ha_timers.shift_section` — Shift all alarms in a section by `±minutes`
- `mc_ha_timers.set_section_target_time` — Shift a section so its anchor alarm lands on `target_time`
- `mc_ha_timers.set_alarm_state` — Arm or disarm an individual alarm
- `mc_ha_timers.start_quick_timer` — Start a quick countdown timer (`duration_seconds`, `label`)
- `mc_ha_timers.cancel_quick_timer` — Cancel a quick timer
- `mc_ha_timers.stop_ringing` — Stop a specific or all ringing alarms (and clear mobile alerts)
- `mc_ha_timers.snooze_ringing` — Snooze a specific or all ringing alarms

### Events
- `mc_ha_timers_alarm_triggered`
- `mc_ha_timers_alarm_stopped`
- `mc_ha_timers_alarm_snoozed`
