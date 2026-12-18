/**
 * MC Timers & Alarms - Native Home Assistant Sidebar Panel
 * Zero-dependency ES Module Web Component styled with Home Assistant CSS variables.
 */

const DOMAIN = "mc_ha_timers";
const DAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const SECTION_ICON_PRESETS = [
  "mdi:alarm",
  "mdi:weather-sunset-up",
  "mdi:calendar-clock",
  "mdi:briefcase-clock",
  "mdi:pill",
  "mdi:dumbbell",
  "mdi:trash-can-outline",
  "mdi:washing-machine",
  "mdi:school",
  "mdi:silverware-fork-knife",
  "mdi:pot-steam",
  "mdi:chef-hat",
  "mdi:bell-ring-outline",
];
const SECTION_COLOR_PRESETS = [
  "#f59e0b",
  "#ef4444",
  "#3b82f6",
  "#10b981",
  "#8b5cf6",
  "#ec4899",
  "#06b6d4",
  "#64748b",
];

function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function toTitleCase(value) {
  const cleaned = String(value || "").trim();
  if (!cleaned) return "";
  return cleaned.replace(/(\{[^}]+\})|([A-Za-z]+(?:['’][A-Za-z]+)*)/g, (match, placeholder, word) => {
    if (placeholder) return placeholder;
    return word[0].toUpperCase() + word.slice(1);
  });
}

function timeToMinutes(hhmm) {
  const [h, m] = String(hhmm || "00:00").split(":").map(Number);
  return (h || 0) * 60 + (m || 0);
}

function minutesToTime(total) {
  const wrapped = ((total % 1440) + 1440) % 1440;
  const h = Math.floor(wrapped / 60);
  const m = wrapped % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

function formatTimeDisplay(hhmm, timeFormat = "12h") {
  if (!hhmm) return "--:--";
  const [h, m] = String(hhmm).split(":").map(Number);
  if (Number.isNaN(h) || Number.isNaN(m)) return hhmm;
  if (timeFormat === "24h") {
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
  }
  const suffix = h < 12 ? "AM" : "PM";
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return `${h12}:${String(m).padStart(2, "0")} ${suffix}`;
}

function formatIsoClock(isoStr, timeFormat = "12h") {
  if (!isoStr) return "";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return "";
  const hhmm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  return formatTimeDisplay(hhmm, timeFormat);
}

function formatCountdown(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  if (hrs > 0) {
    return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function formatPresetLabel(seconds) {
  const s = Number(seconds) || 0;
  if (s >= 3600 && s % 3600 === 0) return `${s / 3600}h`;
  if (s >= 60 && s % 60 === 0) return `${s / 60}m`;
  if (s >= 60) {
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${m}m ${r}s`;
  }
  return `${s}s`;
}

function formatDaysBadge(days) {
  if (!days || days.length === 0) return "One-shot";
  const sorted = [...days].sort((a, b) => a - b);
  if (sorted.length === 7) return "Every day";
  if (sorted.join(",") === "0,1,2,3,4") return "Weekdays";
  if (sorted.join(",") === "5,6") return "Weekends";
  return sorted.map((d) => DAY_LABELS[d]).join(", ");
}

function channelTypeLabel(type) {
  switch (type) {
    case "notify_entity":
      return "Announce / Notify Entity";
    case "mobile_app":
      return "Mobile App Alarm";
    case "tts":
      return "Text-to-Speech";
    case "custom_action":
      return "Custom HA Action";
    default:
      return type;
  }
}

class MCTimersPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._narrow = false;
    this._panel = null;
    this._state = null;
    this._targets = null;
    this._unsub = null;
    this._tickInterval = null;
    this._activeTab = "alarms"; // alarms | timers | notifications | settings
    this._modal = null;
    this._toastTimer = null;
    this._qtForm = {
      label: "",
      hours: 0,
      minutes: 10,
      seconds: 0,
      channelIds: null, // null = follow active default channels until user customizes
    };
    this._initialized = false;
  }

  _isAdmin() {
    return Boolean(this._hass?.user?.is_admin);
  }

  set hass(hass) {
    const first = !this._hass;
    const prevIsAdmin = Boolean(this._hass?.user?.is_admin);
    this._hass = hass;
    const nextIsAdmin = Boolean(hass?.user?.is_admin);
    const menuBtn = this.shadowRoot?.querySelector("ha-menu-button");
    if (menuBtn) {
      menuBtn.hass = hass;
      menuBtn.narrow = this._narrow;
    }
    if (first && this.isConnected) {
      this._connect();
    } else if (prevIsAdmin !== nextIsAdmin && this._state) {
      this._renderContent();
    }
  }

  set narrow(value) {
    this._narrow = Boolean(value);
    const menuBtn = this.shadowRoot?.querySelector("ha-menu-button");
    if (menuBtn) {
      menuBtn.narrow = this._narrow;
    }
  }

  set panel(value) {
    this._panel = value;
  }

  connectedCallback() {
    if (!this._initialized) {
      this._renderShell();
      this._bindGlobalEvents();
      this._initialized = true;
    }
    if (this._hass && !this._unsub) {
      this._connect();
    }
    if (!this._tickInterval) {
      this._tickInterval = window.setInterval(() => this._updateLiveCountdowns(), 1000);
    }
  }

  disconnectedCallback() {
    if (this._unsub) {
      try {
        this._unsub();
      } catch (_err) {
        // ignore unsubscribe errors on disconnect
      }
      this._unsub = null;
    }
    if (this._tickInterval) {
      window.clearInterval(this._tickInterval);
      this._tickInterval = null;
    }
  }

  async _connect() {
    if (!this._hass?.connection) return;
    try {
      this._unsub = await this._hass.connection.subscribeMessage(
        (msg) => {
          this._state = msg;
          this._renderContent();
        },
        { type: `${DOMAIN}/subscribe` }
      );
      const state = await this._callWS(`${DOMAIN}/get_state`);
      this._state = state;
      this._renderContent();
      this._refreshTargets();
    } catch (err) {
      this._showToast(`Connection error: ${err?.message || err}`, true);
    }
  }

  async _refreshTargets() {
    try {
      this._targets = await this._callWS(`${DOMAIN}/discover_targets`);
      if (this._activeTab === "settings" || this._activeTab === "alarms") {
        this._renderContent();
      }
    } catch (_err) {
      // non-fatal
    }
  }

  async _callWS(type, payload = {}) {
    if (!this._hass?.connection) {
      throw new Error("Home Assistant connection unavailable");
    }
    return this._hass.connection.sendMessagePromise({ type, ...payload });
  }

  _showToast(message, isError = false) {
    const toast = this.shadowRoot.getElementById("toast");
    if (!toast) return;
    toast.textContent = message;
    toast.className = `toast visible ${isError ? "error" : ""}`;
    if (this._toastTimer) window.clearTimeout(this._toastTimer);
    this._toastTimer = window.setTimeout(() => {
      toast.className = "toast";
    }, 3200);
  }

  // ------------------------------------------------------------------
  // Shell & Styles
  // ------------------------------------------------------------------

  _renderShell() {
    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: flex;
          flex-direction: column;
          height: 100%;
          min-height: 100vh;
          background: var(--primary-background-color, #111827);
          color: var(--primary-text-color, #e5e7eb);
          font-family: var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif);
          box-sizing: border-box;
        }
        * { box-sizing: border-box; }

        .topbar {
          position: sticky;
          top: 0;
          z-index: 20;
          background: var(--app-header-background-color, var(--primary-color, #03a9f4));
          color: var(--app-header-text-color, #fff);
          box-shadow: 0 2px 6px rgba(0,0,0,0.2);
        }
        .topbar-row {
          display: flex;
          align-items: center;
          gap: 12px;
          padding: 0 16px;
          height: 56px;
        }
        .topbar-title {
          font-size: 20px;
          font-weight: 500;
          display: flex;
          align-items: center;
          gap: 10px;
          white-space: nowrap;
        }
        .spacer { flex: 1; }
        .next-pill {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          background: rgba(255,255,255,0.16);
          padding: 6px 12px;
          border-radius: 999px;
          font-size: 13px;
          font-weight: 500;
          max-width: 360px;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }
        .tabs {
          display: flex;
          gap: 4px;
          padding: 0 12px;
          overflow-x: auto;
          scrollbar-width: none;
        }
        .tabs::-webkit-scrollbar { display: none; }
        .tab-btn {
          appearance: none;
          border: none;
          background: transparent;
          color: inherit;
          opacity: 0.78;
          padding: 10px 16px;
          font-size: 14px;
          font-weight: 500;
          cursor: pointer;
          border-bottom: 3px solid transparent;
          display: inline-flex;
          align-items: center;
          gap: 8px;
          white-space: nowrap;
          transition: opacity 0.15s, border-color 0.15s;
        }
        .tab-btn:hover { opacity: 1; }
        .tab-btn.active {
          opacity: 1;
          border-bottom-color: currentColor;
        }
        .tab-badge {
          background: rgba(255,255,255,0.25);
          padding: 1px 7px;
          border-radius: 999px;
          font-size: 11px;
          font-weight: 600;
        }

        .container {
          width: 100%;
          max-width: 1320px;
          margin: 0 auto;
          padding: 18px 16px 80px;
          flex: 1;
        }

        /* Ringing Banner */
        .ringing-banner {
          background: linear-gradient(135deg, #dc2626, #b91c1c);
          color: #fff;
          border-radius: 14px;
          padding: 16px 20px;
          margin-bottom: 16px;
          display: flex;
          flex-direction: column;
          gap: 12px;
          box-shadow: 0 6px 24px rgba(220,38,38,0.35);
          animation: pulse-ring 1.8s infinite;
        }
        @keyframes pulse-ring {
          0%, 100% { box-shadow: 0 4px 18px rgba(220,38,38,0.35); }
          50% { box-shadow: 0 6px 28px rgba(239,68,68,0.7); }
        }
        .ringing-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 12px;
          flex-wrap: wrap;
        }
        .ringing-info {
          display: flex;
          align-items: center;
          gap: 12px;
        }
        .ringing-title { font-size: 17px; font-weight: 700; }
        .ringing-sub { font-size: 13px; opacity: 0.9; }
        .ringing-actions { display: flex; gap: 8px; flex-wrap: wrap; }

        /* Snoozed strip */
        .snooze-strip {
          display: flex;
          flex-wrap: wrap;
          gap: 8px;
          margin-bottom: 16px;
        }
        .snooze-chip {
          display: inline-flex;
          align-items: center;
          gap: 8px;
          background: var(--card-background-color, #1f2937);
          border: 1px solid var(--warning-color, #f59e0b);
          border-radius: 999px;
          padding: 6px 12px;
          font-size: 13px;
        }

        /* Quick toggles bar */
        .quick-bar {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 12px;
          flex-wrap: wrap;
          background: var(--card-background-color, #1f2937);
          border: 1px solid var(--divider-color, rgba(255,255,255,0.08));
          border-radius: var(--ha-card-border-radius, 12px);
          padding: 12px 16px;
          margin-bottom: 18px;
        }
        .quick-bar-group {
          display: flex;
          align-items: center;
          gap: 10px;
          flex-wrap: wrap;
        }
        .quick-bar-label {
          font-size: 13px;
          font-weight: 600;
          color: var(--secondary-text-color, #9ca3af);
          display: inline-flex;
          align-items: center;
          gap: 6px;
          margin-right: 4px;
        }
        .channel-pill {
          display: inline-flex;
          align-items: center;
          gap: 8px;
          padding: 6px 12px;
          border-radius: 999px;
          border: 1px solid var(--divider-color, rgba(255,255,255,0.12));
          background: var(--secondary-background-color, rgba(255,255,255,0.04));
          color: var(--primary-text-color);
          cursor: pointer;
          font-size: 13px;
          font-weight: 500;
          transition: all 0.15s;
        }
        .channel-pill.on {
          background: color-mix(in srgb, var(--primary-color, #03a9f4) 18%, transparent);
          border-color: var(--primary-color, #03a9f4);
        }

        /* Import callout */
        .callout {
          background: color-mix(in srgb, var(--primary-color, #03a9f4) 12%, var(--card-background-color, #1f2937));
          border: 1px solid color-mix(in srgb, var(--primary-color, #03a9f4) 40%, transparent);
          border-radius: 12px;
          padding: 16px 20px;
          margin-bottom: 18px;
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 16px;
          flex-wrap: wrap;
        }
        .callout-text h3 { margin: 0 0 4px; font-size: 16px; }
        .callout-text p { margin: 0; font-size: 13px; color: var(--secondary-text-color); }

        /* Sections Grid */
        .sections-grid {
          display: grid;
          grid-template-columns: repeat(auto-fit, minmax(420px, 1fr));
          gap: 18px;
          align-items: start;
        }
        @media (max-width: 520px) {
          .sections-grid { grid-template-columns: 1fr; }
          .next-pill { display: none; }
        }

        .card {
          background: var(--card-background-color, #1f2937);
          border: 1px solid var(--divider-color, rgba(255,255,255,0.08));
          border-radius: var(--ha-card-border-radius, 14px);
          box-shadow: var(--ha-card-box-shadow, 0 2px 8px rgba(0,0,0,0.12));
          overflow: hidden;
        }
        .section-card-accent {
          height: 4px;
          background: var(--primary-color, #03a9f4);
        }
        .section-header {
          padding: 14px 16px 10px;
          display: flex;
          align-items: center;
          gap: 12px;
        }
        .section-icon {
          width: 40px;
          height: 40px;
          border-radius: 10px;
          display: flex;
          align-items: center;
          justify-content: center;
          background: color-mix(in srgb, var(--primary-color, #03a9f4) 16%, transparent);
          color: var(--primary-color, #03a9f4);
          flex-shrink: 0;
        }
        .section-title-wrap { flex: 1; min-width: 0; }
        .section-title {
          font-size: 17px;
          font-weight: 600;
          margin: 0;
          display: flex;
          align-items: center;
          gap: 8px;
          flex-wrap: wrap;
        }
        .section-meta {
          font-size: 12px;
          color: var(--secondary-text-color);
          margin-top: 2px;
        }
        .section-toolbar {
          display: flex;
          align-items: center;
          gap: 6px;
          padding: 0 16px 12px;
          flex-wrap: wrap;
          border-bottom: 1px solid var(--divider-color, rgba(255,255,255,0.08));
        }

        /* Alarm rows */
        .alarm-list {
          display: flex;
          flex-direction: column;
        }
        .alarm-row {
          display: flex;
          align-items: center;
          gap: 12px;
          padding: 11px 16px;
          border-bottom: 1px solid var(--divider-color, rgba(255,255,255,0.06));
          transition: background 0.12s;
        }
        .alarm-row:last-child { border-bottom: none; }
        .alarm-row:hover {
          background: var(--secondary-background-color, rgba(255,255,255,0.03));
        }
        .alarm-row.disarmed .alarm-time-btn,
        .alarm-row.disarmed .alarm-name {
          opacity: 0.62;
        }
        .alarm-time-btn {
          appearance: none;
          border: 1px solid var(--divider-color, rgba(255,255,255,0.14));
          background: var(--secondary-background-color, rgba(255,255,255,0.05));
          color: var(--primary-text-color);
          font-size: 14px;
          font-weight: 700;
          font-variant-numeric: tabular-nums;
          padding: 6px 10px;
          border-radius: 8px;
          min-width: 86px;
          text-align: center;
          cursor: pointer;
          flex-shrink: 0;
        }
        .alarm-time-btn:hover {
          border-color: var(--primary-color);
        }
        .alarm-info {
          flex: 1;
          min-width: 0;
          cursor: pointer;
        }
        .alarm-name {
          font-size: 14px;
          font-weight: 500;
          line-height: 1.3;
          word-break: break-word;
        }
        .alarm-badges {
          display: flex;
          align-items: center;
          gap: 6px;
          flex-wrap: wrap;
          margin-top: 3px;
        }
        .badge {
          font-size: 11px;
          padding: 1px 7px;
          border-radius: 6px;
          background: var(--secondary-background-color, rgba(255,255,255,0.08));
          color: var(--secondary-text-color);
          font-weight: 500;
        }
        .badge.anchor {
          background: color-mix(in srgb, #f59e0b 20%, transparent);
          color: #f59e0b;
        }
        .badge.repeat {
          background: color-mix(in srgb, var(--primary-color, #03a9f4) 18%, transparent);
          color: var(--primary-color, #03a9f4);
        }
        .badge.entity {
          background: color-mix(in srgb, #10b981 18%, transparent);
          color: #10b981;
        }
        .alarm-notes {
          font-size: 12px;
          color: var(--secondary-text-color);
          margin-top: 2px;
        }

        /* Toggle Switch */
        .switch {
          position: relative;
          display: inline-block;
          width: 42px;
          height: 24px;
          flex-shrink: 0;
        }
        .switch input {
          opacity: 0;
          width: 0;
          height: 0;
        }
        .slider {
          position: absolute;
          cursor: pointer;
          inset: 0;
          background: var(--disabled-color, rgba(156,163,175,0.35));
          border-radius: 999px;
          transition: background 0.18s;
        }
        .slider::before {
          position: absolute;
          content: "";
          height: 18px;
          width: 18px;
          left: 3px;
          bottom: 3px;
          background: #fff;
          border-radius: 50%;
          transition: transform 0.18s;
          box-shadow: 0 1px 3px rgba(0,0,0,0.3);
        }
        .switch input:checked + .slider {
          background: var(--primary-color, #03a9f4);
        }
        .switch input:checked + .slider::before {
          transform: translateX(18px);
        }

        /* Buttons */
        .btn {
          appearance: none;
          border: 1px solid var(--divider-color, rgba(255,255,255,0.14));
          background: var(--secondary-background-color, rgba(255,255,255,0.06));
          color: var(--primary-text-color);
          border-radius: 8px;
          padding: 7px 12px;
          font-size: 13px;
          font-weight: 500;
          cursor: pointer;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          gap: 6px;
          transition: filter 0.12s, background 0.12s;
        }
        .btn:hover { filter: brightness(1.1); }
        .btn.sm { padding: 5px 9px; font-size: 12px; }
        .btn.primary {
          background: var(--primary-color, #03a9f4);
          color: #fff;
          border-color: transparent;
        }
        .btn.danger {
          background: #dc2626;
          color: #fff;
          border-color: transparent;
        }
        .btn.danger-outline {
          color: #ef4444;
          border-color: rgba(239,68,68,0.4);
          background: transparent;
        }
        .btn.light {
          background: rgba(255,255,255,0.94);
          color: #991b1b;
          border-color: transparent;
          font-weight: 700;
        }
        .btn.light-outline {
          background: rgba(255,255,255,0.16);
          color: #fff;
          border-color: rgba(255,255,255,0.45);
          font-weight: 600;
        }
        .icon-btn {
          appearance: none;
          border: none;
          background: transparent;
          color: var(--secondary-text-color);
          width: 34px;
          height: 34px;
          border-radius: 50%;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          cursor: pointer;
          flex-shrink: 0;
        }
        .icon-btn:hover {
          background: var(--secondary-background-color, rgba(255,255,255,0.08));
          color: var(--primary-text-color);
        }

        /* Quick Timers */
        .timers-layout {
          display: grid;
          grid-template-columns: 1fr 1fr;
          gap: 18px;
          align-items: start;
        }
        @media (max-width: 820px) {
          .timers-layout { grid-template-columns: 1fr; }
        }
        .preset-grid {
          display: grid;
          grid-template-columns: repeat(auto-fill, minmax(84px, 1fr));
          gap: 10px;
          margin-top: 12px;
        }
        .preset-btn {
          appearance: none;
          border: 1px solid var(--divider-color, rgba(255,255,255,0.12));
          background: var(--secondary-background-color, rgba(255,255,255,0.05));
          color: var(--primary-text-color);
          border-radius: 12px;
          padding: 14px 8px;
          font-size: 16px;
          font-weight: 700;
          cursor: pointer;
          transition: transform 0.1s, border-color 0.15s;
        }
        .preset-btn:hover {
          border-color: var(--primary-color);
          transform: translateY(-1px);
        }
        .preset-btn.selected {
          border-color: var(--primary-color, #03a9f4);
          background: color-mix(in srgb, var(--primary-color, #03a9f4) 20%, transparent);
          color: var(--primary-text-color);
        }
        .qt-channel-grid {
          display: flex;
          flex-wrap: wrap;
          gap: 8px;
          margin-top: 6px;
        }
        .qt-channel-chip {
          display: inline-flex;
          align-items: center;
          gap: 7px;
          padding: 7px 11px;
          border-radius: 999px;
          border: 1px solid var(--divider-color, rgba(255,255,255,0.14));
          background: var(--secondary-background-color, rgba(255,255,255,0.04));
          color: var(--primary-text-color);
          cursor: pointer;
          font-size: 13px;
          font-weight: 500;
          user-select: none;
          transition: all 0.15s;
        }
        .qt-channel-chip.selected {
          background: color-mix(in srgb, var(--primary-color, #03a9f4) 18%, transparent);
          border-color: var(--primary-color, #03a9f4);
        }
        .timer-card {
          padding: 16px;
          border-bottom: 1px solid var(--divider-color, rgba(255,255,255,0.08));
        }
        .timer-card:last-child { border-bottom: none; }
        .timer-top {
          display: flex;
          justify-content: space-between;
          align-items: baseline;
          gap: 12px;
        }
        .timer-countdown {
          font-size: 32px;
          font-weight: 700;
          font-variant-numeric: tabular-nums;
          letter-spacing: 0.5px;
        }
        .timer-progress {
          height: 6px;
          background: var(--secondary-background-color, rgba(255,255,255,0.1));
          border-radius: 999px;
          overflow: hidden;
          margin: 10px 0 12px;
        }
        .timer-progress-bar {
          height: 100%;
          background: var(--primary-color, #03a9f4);
          transition: width 0.4s linear;
        }
        .timer-actions {
          display: flex;
          gap: 8px;
          flex-wrap: wrap;
        }

        /* Channels & Settings cards */
        .card-pad { padding: 18px; }
        .card-title {
          font-size: 17px;
          font-weight: 600;
          margin: 0 0 12px;
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
        }
        .channel-item {
          display: flex;
          align-items: center;
          gap: 14px;
          padding: 14px 18px;
          border-bottom: 1px solid var(--divider-color, rgba(255,255,255,0.08));
        }
        .channel-item:last-child { border-bottom: none; }
        .channel-main { flex: 1; min-width: 0; }
        .channel-name { font-size: 15px; font-weight: 600; }
        .channel-sub {
          font-size: 12px;
          color: var(--secondary-text-color);
          margin-top: 2px;
        }

        /* Forms & Modals */
        .modal-backdrop {
          position: fixed;
          inset: 0;
          background: rgba(0,0,0,0.58);
          display: flex;
          align-items: center;
          justify-content: center;
          z-index: 100;
          padding: 16px;
        }
        .modal {
          background: var(--card-background-color, #1f2937);
          color: var(--primary-text-color);
          border: 1px solid var(--divider-color, rgba(255,255,255,0.12));
          border-radius: 16px;
          width: 100%;
          max-width: 520px;
          max-height: 90vh;
          display: flex;
          flex-direction: column;
          box-shadow: 0 18px 48px rgba(0,0,0,0.45);
          overflow: hidden;
        }
        .modal-header {
          padding: 16px 20px;
          border-bottom: 1px solid var(--divider-color, rgba(255,255,255,0.08));
          display: flex;
          align-items: center;
          justify-content: space-between;
        }
        .modal-header h2 { margin: 0; font-size: 18px; font-weight: 600; }
        .modal-body {
          padding: 18px 20px;
          overflow-y: auto;
          display: flex;
          flex-direction: column;
          gap: 14px;
        }
        .modal-footer {
          padding: 14px 20px;
          border-top: 1px solid var(--divider-color, rgba(255,255,255,0.08));
          display: flex;
          align-items: center;
          justify-content: flex-end;
          gap: 8px;
        }
        .modal-footer .left-slot { margin-right: auto; display: flex; gap: 8px; }

        .field { display: flex; flex-direction: column; gap: 5px; }
        .field label {
          font-size: 12px;
          font-weight: 600;
          color: var(--secondary-text-color);
          text-transform: uppercase;
          letter-spacing: 0.4px;
        }
        .field input[type="text"],
        .field input[type="time"],
        .field input[type="number"],
        .field select,
        .field textarea {
          width: 100%;
          padding: 9px 12px;
          border-radius: 8px;
          border: 1px solid var(--divider-color, rgba(255,255,255,0.18));
          background: var(--secondary-background-color, rgba(0,0,0,0.2));
          color: var(--primary-text-color);
          font-size: 14px;
          font-family: inherit;
        }
        .field textarea { min-height: 76px; resize: vertical; font-family: monospace; }
        .field-row {
          display: grid;
          grid-template-columns: 1fr 1fr;
          gap: 12px;
        }
        @media (max-width: 520px) {
          .field-row { grid-template-columns: 1fr; }
        }
        .time-picker-12h {
          display: flex;
          align-items: center;
          gap: 6px;
        }
        .time-picker-12h select {
          width: auto;
          flex: 1;
          min-width: 58px;
          padding: 9px 6px;
          text-align: center;
          font-variant-numeric: tabular-nums;
          font-weight: 600;
        }
        .time-picker-sep {
          font-weight: 700;
          color: var(--secondary-text-color);
        }
        .ampm-toggle {
          display: inline-flex;
          border: 1px solid var(--divider-color, rgba(255,255,255,0.18));
          border-radius: 8px;
          overflow: hidden;
          flex-shrink: 0;
        }
        .ampm-btn {
          appearance: none;
          border: none;
          background: transparent;
          color: var(--secondary-text-color);
          padding: 9px 10px;
          font-size: 13px;
          font-weight: 700;
          cursor: pointer;
          transition: background 0.12s, color 0.12s;
        }
        .ampm-btn.active {
          background: var(--primary-color, #03a9f4);
          color: #fff;
        }
        .checkbox-row {
          display: flex;
          align-items: center;
          gap: 10px;
          font-size: 14px;
          cursor: pointer;
        }
        .checkbox-row input { width: 17px; height: 17px; cursor: pointer; }
        .help-text { font-size: 12px; color: var(--secondary-text-color); }

        .day-pills { display: flex; gap: 6px; flex-wrap: wrap; }
        .day-pill {
          appearance: none;
          border: 1px solid var(--divider-color, rgba(255,255,255,0.18));
          background: transparent;
          color: var(--primary-text-color);
          border-radius: 8px;
          padding: 6px 10px;
          font-size: 12px;
          font-weight: 600;
          cursor: pointer;
        }
        .day-pill.selected {
          background: var(--primary-color, #03a9f4);
          border-color: var(--primary-color, #03a9f4);
          color: #fff;
        }

        .icon-picker { display: flex; flex-wrap: wrap; gap: 6px; }
        .icon-choice {
          width: 36px;
          height: 36px;
          border-radius: 8px;
          border: 1px solid var(--divider-color, rgba(255,255,255,0.14));
          background: transparent;
          color: var(--primary-text-color);
          cursor: pointer;
          display: flex;
          align-items: center;
          justify-content: center;
        }
        .icon-choice.selected {
          border-color: var(--primary-color);
          background: color-mix(in srgb, var(--primary-color) 20%, transparent);
        }
        .color-picker { display: flex; gap: 8px; flex-wrap: wrap; }
        .color-swatch {
          width: 28px;
          height: 28px;
          border-radius: 50%;
          border: 2px solid transparent;
          cursor: pointer;
        }
        .color-swatch.selected {
          border-color: #fff;
          box-shadow: 0 0 0 2px var(--primary-color);
        }

        .preview-box {
          background: var(--secondary-background-color, rgba(0,0,0,0.2));
          border-radius: 10px;
          padding: 10px 12px;
          max-height: 200px;
          overflow-y: auto;
          font-size: 13px;
        }
        .preview-row {
          display: flex;
          justify-content: space-between;
          gap: 8px;
          padding: 4px 0;
          border-bottom: 1px solid var(--divider-color, rgba(255,255,255,0.06));
        }
        .preview-row:last-child { border-bottom: none; }

        .empty-state {
          text-align: center;
          padding: 40px 20px;
          color: var(--secondary-text-color);
        }
        .empty-state h3 { color: var(--primary-text-color); margin: 12px 0 6px; }

        .code-block {
          background: rgba(0,0,0,0.28);
          border: 1px solid var(--divider-color, rgba(255,255,255,0.1));
          border-radius: 8px;
          padding: 12px;
          font-family: monospace;
          font-size: 12px;
          white-space: pre-wrap;
          overflow-x: auto;
        }

        .toast {
          position: fixed;
          bottom: 24px;
          left: 50%;
          transform: translateX(-50%) translateY(80px);
          background: #111827;
          color: #fff;
          border: 1px solid rgba(255,255,255,0.14);
          padding: 10px 18px;
          border-radius: 999px;
          font-size: 13px;
          font-weight: 500;
          z-index: 200;
          opacity: 0;
          transition: transform 0.2s, opacity 0.2s;
          box-shadow: 0 8px 24px rgba(0,0,0,0.4);
          pointer-events: none;
        }
        .toast.visible {
          opacity: 1;
          transform: translateX(-50%) translateY(0);
        }
        .toast.error { background: #b91c1c; }
      </style>

      <header class="topbar">
        <div class="topbar-row">
          <ha-menu-button></ha-menu-button>
          <div class="topbar-title">
            <ha-icon icon="mdi:alarm-multiple"></ha-icon>
            <span>Alarms &amp; Timers</span>
          </div>
          <div class="spacer"></div>
          <div class="next-pill" id="header-next-pill">
            <ha-icon icon="mdi:clock-outline" style="--mdc-icon-size:16px"></ha-icon>
            <span>Loading...</span>
          </div>
        </div>
        <nav class="tabs" id="tab-bar"></nav>
      </header>

      <main class="container" id="main-content">
        <div class="empty-state">Loading alarms...</div>
      </main>

      <div id="modal-root"></div>
      <div id="toast" class="toast"></div>
    `;

    const menuBtn = this.shadowRoot.querySelector("ha-menu-button");
    if (menuBtn && this._hass) {
      menuBtn.hass = this._hass;
      menuBtn.narrow = this._narrow;
    }
  }

  // ------------------------------------------------------------------
  // Event Delegation
  // ------------------------------------------------------------------

  _bindGlobalEvents() {
    this.shadowRoot.addEventListener("click", (ev) => {
      const target = ev.target.closest("[data-action]");
      if (!target) return;
      const action = target.dataset.action;
      this._handleClickAction(action, target, ev);
    });

    this.shadowRoot.addEventListener("change", (ev) => {
      const target = ev.target.closest("[data-change]");
      if (!target) return;
      this._handleChangeAction(target.dataset.change, target);
    });

    this.shadowRoot.addEventListener("input", (ev) => {
      const target = ev.target.closest("[data-input]");
      if (!target) return;
      this._handleInputAction(target.dataset.input, target);
    });
  }

  async _handleClickAction(action, el, ev) {
    try {
      switch (action) {
        case "switch-tab":
          this._activeTab = el.dataset.tab;
          this._renderContent();
          break;

        // Ringing controls
        case "stop-ringing":
          await this._callWS(`${DOMAIN}/ringing/stop`, {
            ring_id: el.dataset.ringId || null,
          });
          this._showToast("Alarm stopped");
          break;

        case "snooze-ringing":
          await this._callWS(`${DOMAIN}/ringing/snooze`, {
            ring_id: el.dataset.ringId || null,
          });
          this._showToast("Alarm snoozed");
          break;

        case "cancel-snooze":
          await this._callWS(`${DOMAIN}/snooze/cancel`, {
            snooze_id: el.dataset.snoozeId,
          });
          this._showToast("Snoozed alarm cancelled");
          break;

        // Quick channel toggle pill
        case "toggle-channel-pill": {
          const cid = el.dataset.channelId;
          const ch = this._state?.channels?.find((c) => c.id === cid);
          if (ch) {
            await this._callWS(`${DOMAIN}/channel/toggle`, {
              channel_id: cid,
              enabled: !ch.enabled,
            });
          }
          break;
        }

        // Sections
        case "open-create-section":
          this._openSectionModal(null);
          break;

        case "open-edit-section":
          this._openSectionModal(
            this._state?.sections?.find((s) => s.id === el.dataset.sectionId) || null
          );
          break;

        case "arm-section":
          await this._callWS(`${DOMAIN}/section/arm_all`, {
            section_id: el.dataset.sectionId,
          });
          this._showToast("Armed all alarms in section");
          break;

        case "disarm-section":
          await this._callWS(`${DOMAIN}/section/disarm_all`, {
            section_id: el.dataset.sectionId,
          });
          this._showToast("Disarmed all alarms in section");
          break;

        case "open-shift-section":
          this._openShiftModal(el.dataset.sectionId);
          break;

        // Alarms
        case "open-create-alarm":
          this._openAlarmModal(el.dataset.sectionId, null);
          break;

        case "open-edit-alarm": {
          const alarm = this._state?.alarms?.find((a) => a.id === el.dataset.alarmId);
          if (alarm) this._openAlarmModal(alarm.section_id, alarm);
          break;
        }

        // Quick Timers
        case "select-preset-timer": {
          const secs = Math.max(1, Number(el.dataset.seconds) || 0);
          this._qtForm.hours = Math.floor(secs / 3600);
          this._qtForm.minutes = Math.floor((secs % 3600) / 60);
          this._qtForm.seconds = secs % 60;
          this._renderContent();
          break;
        }

        case "toggle-qt-channel": {
          const cid = el.dataset.channelId;
          const channels = this._state?.channels || [];
          const current = new Set(this._getSelectedQuickTimerChannels(channels));
          if (current.has(cid)) {
            current.delete(cid);
          } else {
            current.add(cid);
          }
          this._qtForm.channelIds = Array.from(current);
          this._renderContent();
          break;
        }

        case "qt-channels-all": {
          const channels = this._state?.channels || [];
          this._qtForm.channelIds = channels.map((c) => c.id);
          this._renderContent();
          break;
        }

        case "qt-channels-defaults": {
          this._qtForm.channelIds = null;
          this._renderContent();
          break;
        }

        case "qt-channels-clear": {
          this._qtForm.channelIds = [];
          this._renderContent();
          break;
        }

        case "start-quick-timer": {
          const h = Math.max(0, Number(this.shadowRoot.getElementById("qt-hours")?.value || 0));
          const m = Math.max(0, Number(this.shadowRoot.getElementById("qt-minutes")?.value || 0));
          const s = Math.max(0, Number(this.shadowRoot.getElementById("qt-seconds")?.value || 0));
          const rawLabel = (this.shadowRoot.getElementById("qt-label-input")?.value || "").trim();
          const label = rawLabel ? toTitleCase(rawLabel) : "";
          const total = h * 3600 + m * 60 + s;
          if (total <= 0) {
            this._showToast("Select a preset or enter a duration greater than 0", true);
            return;
          }
          const channels = this._state?.channels || [];
          const selectedChannels = this._getSelectedQuickTimerChannels(channels);
          if (channels.length > 0 && selectedChannels.length === 0) {
            this._showToast("Select at least one notification channel", true);
            return;
          }
          await this._callWS(`${DOMAIN}/timer/start`, {
            duration_seconds: total,
            label,
            channel_ids: channels.length > 0 ? selectedChannels : null,
          });
          this._qtForm.label = "";
          const labelInput = this.shadowRoot.getElementById("qt-label-input");
          if (labelInput) labelInput.value = "";
          this._showToast(`Started ${formatPresetLabel(total)} timer`);
          break;
        }

        case "pause-timer":
          await this._callWS(`${DOMAIN}/timer/pause`, { timer_id: el.dataset.timerId });
          break;

        case "resume-timer":
          await this._callWS(`${DOMAIN}/timer/resume`, { timer_id: el.dataset.timerId });
          break;

        case "adjust-timer":
          await this._callWS(`${DOMAIN}/timer/adjust`, {
            timer_id: el.dataset.timerId,
            delta_seconds: Number(el.dataset.delta),
          });
          break;

        case "cancel-timer":
          await this._callWS(`${DOMAIN}/timer/cancel`, { timer_id: el.dataset.timerId });
          this._showToast("Timer cancelled");
          break;

        // Channels
        case "open-create-channel":
          if (!this._isAdmin()) return;
          await this._refreshTargets();
          this._openChannelModal(null);
          break;

        case "open-edit-channel": {
          if (!this._isAdmin()) return;
          await this._refreshTargets();
          const ch = this._state?.channels?.find((c) => c.id === el.dataset.channelId);
          if (ch) this._openChannelModal(ch);
          break;
        }

        case "test-channel":
          await this._callWS(`${DOMAIN}/channel/test`, {
            channel_id: el.dataset.channelId,
          });
          this._showToast("Test alert dispatched!");
          break;

        // Importers
        case "open-import-helpers":
          await this._refreshTargets();
          this._openImportHelpersModal();
          break;

        // Modal controls
        case "close-modal":
          if (ev.target === el || el.tagName === "BUTTON") {
            this._closeModal();
          }
          break;

        case "select-icon": {
          const container = el.closest(".icon-picker");
          container?.querySelectorAll(".icon-choice").forEach((b) => b.classList.remove("selected"));
          el.classList.add("selected");
          const input = this.shadowRoot.getElementById("modal-icon-input");
          if (input) input.value = el.dataset.icon;
          break;
        }

        case "select-color": {
          const container = el.closest(".color-picker");
          container?.querySelectorAll(".color-swatch").forEach((b) => b.classList.remove("selected"));
          el.classList.add("selected");
          const input = this.shadowRoot.getElementById("modal-color-input");
          if (input) input.value = el.dataset.color;
          break;
        }

        case "toggle-day-pill":
          el.classList.toggle("selected");
          break;

        case "select-ampm": {
          const prefix = el.dataset.prefix;
          const period = el.dataset.period;
          const hidden = this.shadowRoot.getElementById(`${prefix}-ampm`);
          if (hidden) hidden.value = period;
          const group = el.closest(".ampm-toggle");
          group?.querySelectorAll(".ampm-btn").forEach((b) => {
            b.classList.toggle("active", b.dataset.period === period);
          });
          if (el.dataset.onChange === "shift-preview-update") {
            this._updateShiftPreview();
          } else if (el.dataset.onChange === "alarm-time-edited") {
            const enabledCb = this.shadowRoot.getElementById("alm-enabled");
            if (enabledCb) enabledCb.checked = true;
          }
          break;
        }

        case "save-section":
          await this._submitSectionModal();
          break;

        case "delete-section":
          await this._deleteSectionFromModal();
          break;

        case "save-alarm":
          await this._submitAlarmModal();
          break;

        case "delete-alarm":
          await this._deleteAlarmFromModal();
          break;

        case "test-alarm":
          if (this._modal?.alarm?.id) {
            await this._callWS(`${DOMAIN}/alarm/test`, {
              alarm_id: this._modal.alarm.id,
            });
            this._showToast("Alarm test triggered!");
          }
          break;

        case "apply-quick-shift": {
          const delta = Number(el.dataset.delta);
          await this._callWS(`${DOMAIN}/section/shift`, {
            section_id: this._modal.sectionId,
            delta_minutes: delta,
          });
          this._showToast(`Shifted section by ${delta > 0 ? "+" : ""}${delta} min`);
          this._closeModal();
          break;
        }

        case "apply-custom-shift": {
          const val = Number(this.shadowRoot.getElementById("shift-custom-minutes")?.value || 0);
          if (!val) {
            this._showToast("Enter a non-zero minute offset", true);
            return;
          }
          await this._callWS(`${DOMAIN}/section/shift`, {
            section_id: this._modal.sectionId,
            delta_minutes: val,
          });
          this._showToast(`Shifted section by ${val > 0 ? "+" : ""}${val} min`);
          this._closeModal();
          break;
        }

        case "apply-target-time": {
          const anchorId = this.shadowRoot.getElementById("shift-anchor-select")?.value;
          const targetTime = this._readTimePicker("shift-target-time");
          if (!targetTime) {
            this._showToast("Choose a target time", true);
            return;
          }
          const res = await this._callWS(`${DOMAIN}/section/set_target_time`, {
            section_id: this._modal.sectionId,
            target_time: targetTime,
            anchor_alarm_id: anchorId || null,
          });
          const sign = res.delta_minutes >= 0 ? "+" : "";
          this._showToast(
            `Adjusted ${res.shifted_count} alarms (${sign}${res.delta_minutes} min)`
          );
          this._closeModal();
          break;
        }

        case "save-channel":
          if (!this._isAdmin()) return;
          await this._submitChannelModal();
          break;

        case "notify-entities-select-all":
          this.shadowRoot.querySelectorAll(".ch-notify-entity-cb").forEach((cb) => {
            cb.checked = true;
          });
          break;

        case "notify-entities-clear":
          this.shadowRoot.querySelectorAll(".ch-notify-entity-cb").forEach((cb) => {
            cb.checked = false;
          });
          break;

        case "delete-channel":
          if (!this._isAdmin()) return;
          await this._deleteChannelFromModal();
          break;

        case "submit-import-helpers":
          await this._submitImportHelpersModal();
          break;

        case "save-settings":
          await this._submitSettings();
          break;
      }
    } catch (err) {
      this._showToast(err?.message || String(err), true);
    }
  }

  async _handleChangeAction(action, el) {
    try {
      switch (action) {
        case "toggle-alarm":
          await this._callWS(`${DOMAIN}/alarm/toggle`, {
            alarm_id: el.dataset.alarmId,
            enabled: el.checked,
          });
          break;

        case "toggle-channel":
          await this._callWS(`${DOMAIN}/channel/toggle`, {
            channel_id: el.dataset.channelId,
            enabled: el.checked,
          });
          break;

        case "channel-type-changed":
          this._renderChannelTypeFields(el.value, {});
          break;

        case "alarm-override-channels-toggle": {
          const box = this.shadowRoot.getElementById("alarm-channels-box");
          if (box) box.style.display = el.checked ? "flex" : "none";
          break;
        }

        case "shift-preview-update":
          this._updateShiftPreview();
          break;

        case "alarm-time-edited": {
          const enabledCb = this.shadowRoot.getElementById("alm-enabled");
          if (enabledCb) enabledCb.checked = true;
          break;
        }

        case "toggle-repeat-fields": {
          const box = this.shadowRoot.getElementById("ch-repeat-options-box");
          if (box) box.style.display = el.checked ? "flex" : "none";
          break;
        }
      }
    } catch (err) {
      this._showToast(err?.message || String(err), true);
    }
  }

  _handleInputAction(action, el) {
    if (action === "qt-label") {
      this._qtForm.label = el.value;
    } else if (action === "qt-duration") {
      const h = Math.max(0, Number(this.shadowRoot.getElementById("qt-hours")?.value || 0));
      const m = Math.max(0, Number(this.shadowRoot.getElementById("qt-minutes")?.value || 0));
      const s = Math.max(0, Number(this.shadowRoot.getElementById("qt-seconds")?.value || 0));
      this._qtForm.hours = h;
      this._qtForm.minutes = m;
      this._qtForm.seconds = s;
      const total = h * 3600 + m * 60 + s;
      this.shadowRoot.querySelectorAll(".preset-btn").forEach((btn) => {
        btn.classList.toggle("selected", Number(btn.dataset.seconds) === total);
      });
      const startLabel = this.shadowRoot.getElementById("qt-start-btn-label");
      if (startLabel) {
        startLabel.textContent = total > 0 ? `Start ${formatPresetLabel(total)} Timer` : "Start Timer";
      }
    } else if (action === "shift-preview-update") {
      this._updateShiftPreview();
    } else if (action === "alarm-time-edited") {
      const enabledCb = this.shadowRoot.getElementById("alm-enabled");
      if (enabledCb) enabledCb.checked = true;
    }
  }

  _getSelectedQuickTimerChannels(channels) {
    const validIds = new Set(channels.map((c) => c.id));
    if (this._qtForm.channelIds !== null) {
      return this._qtForm.channelIds.filter((id) => validIds.has(id));
    }
    const activeDefaults = channels.filter((c) => c.is_default && c.enabled).map((c) => c.id);
    if (activeDefaults.length > 0) return activeDefaults;
    const defaults = channels.filter((c) => c.is_default).map((c) => c.id);
    if (defaults.length > 0) return defaults;
    return channels.filter((c) => c.enabled).map((c) => c.id);
  }

  // ------------------------------------------------------------------
  // Main Rendering
  // ------------------------------------------------------------------

  _renderContent() {
    if (!this._state) return;
    const {
      sections = [],
      alarms = [],
      channels = [],
      quick_timers = [],
      snoozed_alarms = [],
      ringing_alarms = [],
      next_alarm = null,
      settings = {},
    } = this._state;

    const timeFmt = settings.time_format || "12h";

    // Header Next Alarm pill
    const headerPill = this.shadowRoot.getElementById("header-next-pill");
    if (headerPill) {
      if (next_alarm) {
        headerPill.innerHTML = `
          <ha-icon icon="mdi:alarm" style="--mdc-icon-size:16px"></ha-icon>
          <span>Next: ${escapeHtml(next_alarm.formatted_state)}</span>
        `;
      } else {
        headerPill.innerHTML = `
          <ha-icon icon="mdi:alarm-off" style="--mdc-icon-size:16px"></ha-icon>
          <span>No active alarms</span>
        `;
      }
    }

    // Tabs
    const armedCount = alarms.filter((a) => a.enabled).length;
    const activeTimersCount = quick_timers.length;
    const activeChannelsCount = channels.filter((c) => c.enabled).length;
    const tabBar = this.shadowRoot.getElementById("tab-bar");
    if (tabBar) {
      const tabs = [
        { id: "alarms", label: "Alarms", icon: "mdi:alarm", badge: armedCount || null },
        {
          id: "timers",
          label: "Quick Timers",
          icon: "mdi:timer-sand",
          badge: activeTimersCount || null,
        },
        {
          id: "notifications",
          label: "Notifications",
          icon: "mdi:bell-ring-outline",
          badge: activeChannelsCount || null,
        },
        { id: "settings", label: "Settings", icon: "mdi:cog-outline", badge: null },
      ];
      tabBar.innerHTML = tabs
        .map(
          (t) => `
          <button class="tab-btn ${this._activeTab === t.id ? "active" : ""}"
                  data-action="switch-tab" data-tab="${t.id}">
            <ha-icon icon="${t.icon}" style="--mdc-icon-size:18px"></ha-icon>
            <span>${t.label}</span>
            ${t.badge ? `<span class="tab-badge">${t.badge}</span>` : ""}
          </button>
        `
        )
        .join("");
    }

    const main = this.shadowRoot.getElementById("main-content");
    if (!main) return;

    let html = "";

    // Ringing Banner (always visible on all tabs!)
    if (ringing_alarms.length > 0) {
      html += `
        <div class="ringing-banner">
          ${ringing_alarms
            .map(
              (r) => `
            <div class="ringing-row">
              <div class="ringing-info">
                <ha-icon icon="mdi:bell-ring" style="--mdc-icon-size:28px"></ha-icon>
                <div>
                  <div class="ringing-title">${escapeHtml(r.name)}</div>
                  <div class="ringing-sub">${escapeHtml(r.section_name || "Alarm")} — Ringing now</div>
                </div>
              </div>
              <div class="ringing-actions">
                <button class="btn light-outline" data-action="snooze-ringing" data-ring-id="${escapeHtml(r.ring_id)}">
                  <ha-icon icon="mdi:alarm-snooze" style="--mdc-icon-size:16px"></ha-icon>
                  Snooze (${r.snooze_minutes}m)
                </button>
                <button class="btn light" data-action="stop-ringing" data-ring-id="${escapeHtml(r.ring_id)}">
                  <ha-icon icon="mdi:stop-circle" style="--mdc-icon-size:16px"></ha-icon>
                  Stop Alarm
                </button>
              </div>
            </div>
          `
            )
            .join("")}
          ${
            ringing_alarms.length > 1
              ? `<div style="display:flex;justify-content:flex-end">
                   <button class="btn light" data-action="stop-ringing">Stop All Ringing</button>
                 </div>`
              : ""
          }
        </div>
      `;
    }

    // Snoozed alarms strip
    if (snoozed_alarms.length > 0) {
      html += `
        <div class="snooze-strip">
          ${snoozed_alarms
            .map(
              (sn) => `
            <div class="snooze-chip">
              <ha-icon icon="mdi:alarm-snooze" style="--mdc-icon-size:16px;color:#f59e0b"></ha-icon>
              <span><b>${escapeHtml(sn.name)}</b> snoozed until ${escapeHtml(formatIsoClock(sn.fires_at, timeFmt))}</span>
              <span data-countdown-until="${escapeHtml(sn.fires_at)}" style="font-variant-numeric:tabular-nums;color:var(--secondary-text-color)"></span>
              <button class="icon-btn" style="width:24px;height:24px" title="Cancel snooze"
                      data-action="cancel-snooze" data-snooze-id="${escapeHtml(sn.id)}">
                <ha-icon icon="mdi:close" style="--mdc-icon-size:15px"></ha-icon>
              </button>
            </div>
          `
            )
            .join("")}
        </div>
      `;
    }

    if (this._activeTab === "alarms") {
      html += this._renderAlarmsTab(sections, alarms, channels, timeFmt);
    } else if (this._activeTab === "timers") {
      html += this._renderTimersTab(quick_timers, channels, timeFmt);
    } else if (this._activeTab === "notifications") {
      html += this._renderNotificationsTab(channels);
    } else if (this._activeTab === "settings") {
      html += this._renderSettingsTab(settings);
    }

    main.innerHTML = html;
    this._updateLiveCountdowns();
  }

  _renderAlarmsTab(sections, alarms, channels, timeFmt) {
    const isAdmin = this._isAdmin();
    const quickChannels = channels.filter((c) => c.show_quick_toggle);
    let html = `
      <div class="quick-bar">
        <div class="quick-bar-group">
          <span class="quick-bar-label">
            <ha-icon icon="mdi:bell-ring-outline" style="--mdc-icon-size:16px"></ha-icon>
            Alerts:
          </span>
          ${
            quickChannels.length > 0
              ? quickChannels
                  .map(
                    (c) => `
                <button class="channel-pill ${c.enabled ? "on" : ""}"
                        data-action="toggle-channel-pill"
                        data-channel-id="${escapeHtml(c.id)}">
                  <ha-icon icon="${escapeHtml(c.icon || "mdi:bell-ring")}" style="--mdc-icon-size:16px"></ha-icon>
                  <span>${escapeHtml(c.name)}</span>
                  <ha-icon icon="${c.enabled ? "mdi:check-circle" : "mdi:circle-outline"}" style="--mdc-icon-size:16px"></ha-icon>
                </button>
              `
                  )
                  .join("")
              : `<button class="btn sm" data-action="switch-tab" data-tab="notifications">
                   ${isAdmin ? "Configure notification alerts" : "View notification alerts"}
                 </button>`
          }
        </div>
        <div class="quick-bar-group">
          <button class="btn primary" data-action="open-create-section">
            <ha-icon icon="mdi:plus" style="--mdc-icon-size:18px"></ha-icon>
            New Section
          </button>
        </div>
      </div>
    `;

    if (sections.length === 0) {
      html += `
        <div class="card empty-state">
          <ha-icon icon="mdi:alarm-plus" style="--mdc-icon-size:48px;opacity:0.6"></ha-icon>
          <h3>No alarm sections yet</h3>
          <p>Create sections like <b>Morning Routine</b>, <b>Workday</b>, or <b>Medication</b> to organize your alarms.</p>
          <div style="margin-top:16px;display:flex;gap:10px;justify-content:center;flex-wrap:wrap">
            <button class="btn primary" data-action="open-create-section">
              <ha-icon icon="mdi:plus" style="--mdc-icon-size:18px"></ha-icon>
              Create First Section
            </button>
            <button class="btn" data-action="open-import-helpers">
              <ha-icon icon="mdi:import" style="--mdc-icon-size:18px"></ha-icon>
              Import HA Helpers
            </button>
          </div>
        </div>
      `;
      return html;
    }

    html += `<div class="sections-grid">`;
    for (const sec of sections) {
      const sortBy = sec.sort_by || "time_asc";
      const secAlarms = alarms
        .filter((a) => a.section_id === sec.id)
        .sort((a, b) => {
          if (sortBy === "time_desc") {
            return timeToMinutes(b.time) - timeToMinutes(a.time) || a.name.localeCompare(b.name);
          }
          if (sortBy === "name_asc") {
            return a.name.localeCompare(b.name) || timeToMinutes(a.time) - timeToMinutes(b.time);
          }
          if (sortBy === "name_desc") {
            return b.name.localeCompare(a.name) || timeToMinutes(a.time) - timeToMinutes(b.time);
          }
          return timeToMinutes(a.time) - timeToMinutes(b.time) || a.name.localeCompare(b.name);
        });
      const armed = secAlarms.filter((a) => a.enabled).length;
      const accent = sec.color || "var(--primary-color, #03a9f4)";

      html += `
        <section class="card">
          <div class="section-card-accent" style="background:${escapeHtml(accent)}"></div>
          <div class="section-header">
            <div class="section-icon" style="color:${escapeHtml(accent)};background:color-mix(in srgb, ${escapeHtml(accent)} 16%, transparent)">
              <ha-icon icon="${escapeHtml(sec.icon || "mdi:alarm")}"></ha-icon>
            </div>
            <div class="section-title-wrap">
              <h3 class="section-title">${escapeHtml(sec.name)}</h3>
              <div class="section-meta">
                ${armed} of ${secAlarms.length} armed
                ${sec.notes ? ` · ${escapeHtml(sec.notes)}` : ""}
              </div>
            </div>
            <button class="icon-btn" title="Edit section" data-action="open-edit-section" data-section-id="${escapeHtml(sec.id)}">
              <ha-icon icon="mdi:pencil-outline" style="--mdc-icon-size:20px"></ha-icon>
            </button>
            <button class="icon-btn" title="Add alarm to section" data-action="open-create-alarm" data-section-id="${escapeHtml(sec.id)}">
              <ha-icon icon="mdi:plus-circle-outline" style="--mdc-icon-size:22px"></ha-icon>
            </button>
          </div>

          <div class="section-toolbar">
            <button class="btn sm" data-action="arm-section" data-section-id="${escapeHtml(sec.id)}" ${secAlarms.length === 0 ? "disabled" : ""}>
              <ha-icon icon="mdi:check-all" style="--mdc-icon-size:15px"></ha-icon>
              Arm All
            </button>
            <button class="btn sm" data-action="disarm-section" data-section-id="${escapeHtml(sec.id)}" ${secAlarms.length === 0 ? "disabled" : ""}>
              <ha-icon icon="mdi:close-octagon-outline" style="--mdc-icon-size:15px"></ha-icon>
              Disarm All
            </button>
            <button class="btn sm" data-action="open-shift-section" data-section-id="${escapeHtml(sec.id)}" ${secAlarms.length === 0 ? "disabled" : ""}>
              <ha-icon icon="mdi:clock-edit-outline" style="--mdc-icon-size:15px"></ha-icon>
              Target Time / Shift
            </button>
            <div class="spacer"></div>
            <button class="btn sm primary" data-action="open-create-alarm" data-section-id="${escapeHtml(sec.id)}">
              <ha-icon icon="mdi:plus" style="--mdc-icon-size:15px"></ha-icon>
              Alarm
            </button>
          </div>

          <div class="alarm-list">
            ${
              secAlarms.length === 0
                ? `<div class="empty-state" style="padding:24px">No alarms in this section yet.</div>`
                : secAlarms
                    .map((a) => {
                      const isAnchor = sec.anchor_alarm_id === a.id;
                      const isRepeat = a.days && a.days.length > 0;
                      const hasCustomChannels = a.channel_ids !== null && a.channel_ids !== undefined;
                      return `
                      <div class="alarm-row ${a.enabled ? "armed" : "disarmed"}">
                        <button class="alarm-time-btn" title="Edit alarm time"
                                data-action="open-edit-alarm" data-alarm-id="${escapeHtml(a.id)}">
                          ${escapeHtml(formatTimeDisplay(a.time, timeFmt))}
                        </button>
                        <div class="alarm-info" data-action="open-edit-alarm" data-alarm-id="${escapeHtml(a.id)}">
                          <div class="alarm-name">${escapeHtml(a.name)}</div>
                          ${a.notes ? `<div class="alarm-notes">${escapeHtml(a.notes)}</div>` : ""}
                          <div class="alarm-badges">
                            ${
                              isRepeat
                                ? `<span class="badge repeat">${escapeHtml(formatDaysBadge(a.days))}</span>`
                                : ""
                            }
                            ${isAnchor ? `<span class="badge anchor">★ Target Anchor</span>` : ""}
                            ${a.expose_entity ? `<span class="badge entity">HA Switch</span>` : ""}
                            ${hasCustomChannels ? `<span class="badge">Custom Alerts</span>` : ""}
                          </div>
                        </div>
                        <label class="switch" title="${a.enabled ? "Disarm" : "Arm"}">
                          <input type="checkbox" ${a.enabled ? "checked" : ""}
                                 data-change="toggle-alarm" data-alarm-id="${escapeHtml(a.id)}">
                          <span class="slider"></span>
                        </label>
                      </div>
                    `;
                    })
                    .join("")
            }
          </div>
        </section>
      `;
    }
    html += `</div>`;
    return html;
  }

  _renderTimersTab(quickTimers, channels, timeFmt) {
    const presets = this._state?.quick_timer_presets || [60, 180, 300, 600, 900, 1200, 1800, 2700, 3600];
    const selectedChannels = new Set(this._getSelectedQuickTimerChannels(channels));
    const channelMap = new Map(channels.map((c) => [c.id, c]));

    const formTotal =
      (Number(this._qtForm.hours) || 0) * 3600 +
      (Number(this._qtForm.minutes) || 0) * 60 +
      (Number(this._qtForm.seconds) || 0);

    const sortedTimers = [...quickTimers].sort((a, b) => {
      if (a.paused !== b.paused) return a.paused ? 1 : -1;
      return (a.finishes_at || "").localeCompare(b.finishes_at || "");
    });

    return `
      <div class="timers-layout">
        <div class="card card-pad">
          <div class="card-title">
            <span>New Quick Timer</span>
            <ha-icon icon="mdi:timer-plus-outline" style="color:var(--primary-color)"></ha-icon>
          </div>
          <div class="field">
            <label>Optional Label</label>
            <input type="text" id="qt-label-input" placeholder="e.g. Laundry, Break Timer, Tea"
                   value="${escapeHtml(this._qtForm.label)}" data-input="qt-label">
          </div>

          <div class="field" style="margin-top:14px">
            <label>Quick Presets (tap to select duration)</label>
            <div class="preset-grid" style="margin-top:6px">
              ${presets
                .map(
                  (sec) => `
                <button type="button" class="preset-btn ${formTotal === sec ? "selected" : ""}"
                        data-action="select-preset-timer" data-seconds="${sec}">
                  ${escapeHtml(formatPresetLabel(sec))}
                </button>
              `
                )
                .join("")}
            </div>
          </div>

          <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px;margin-top:16px">
            <div class="field">
              <label>Hours</label>
              <input type="number" id="qt-hours" min="0" max="23"
                     value="${Number(this._qtForm.hours) || 0}" data-input="qt-duration">
            </div>
            <div class="field">
              <label>Minutes</label>
              <input type="number" id="qt-minutes" min="0" max="59"
                     value="${Number(this._qtForm.minutes) || 0}" data-input="qt-duration">
            </div>
            <div class="field">
              <label>Seconds</label>
              <input type="number" id="qt-seconds" min="0" max="59"
                     value="${Number(this._qtForm.seconds) || 0}" data-input="qt-duration">
            </div>
          </div>

          ${
            channels.length > 0
              ? `
                <div class="field" style="margin-top:16px">
                  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
                    <label style="margin:0">Alert Channels (${selectedChannels.size} selected)</label>
                    <div style="display:flex;gap:6px">
                      <button type="button" class="btn sm" data-action="qt-channels-all">All</button>
                      <button type="button" class="btn sm" data-action="qt-channels-defaults">Defaults</button>
                      <button type="button" class="btn sm" data-action="qt-channels-clear">Clear</button>
                    </div>
                  </div>
                  <div class="qt-channel-grid">
                    ${channels
                      .map((c) => {
                        const isSel = selectedChannels.has(c.id);
                        return `
                        <button type="button" class="qt-channel-chip ${isSel ? "selected" : ""}"
                                data-action="toggle-qt-channel" data-channel-id="${escapeHtml(c.id)}">
                          <ha-icon icon="${escapeHtml(c.icon || "mdi:bell-ring")}" style="--mdc-icon-size:16px"></ha-icon>
                          <span>${escapeHtml(c.name)}</span>
                          ${!c.enabled ? `<span class="badge" style="font-size:10px;padding:0 5px">Off</span>` : ""}
                          <ha-icon icon="${isSel ? "mdi:check-circle" : "mdi:circle-outline"}" style="--mdc-icon-size:16px"></ha-icon>
                        </button>
                      `;
                      })
                      .join("")}
                  </div>
                </div>
              `
              : `<div class="help-text" style="margin-top:14px">${
                  this._isAdmin()
                    ? "No notification channels configured yet — configure them under the <b>Notifications</b> tab."
                    : "No notification channels configured yet — ask a Home Assistant administrator to set them up."
                }</div>`
          }

          <button class="btn primary" style="width:100%;margin-top:18px;padding:11px 16px;font-size:15px"
                  data-action="start-quick-timer">
            <ha-icon icon="mdi:play" style="--mdc-icon-size:20px"></ha-icon>
            <span id="qt-start-btn-label">${formTotal > 0 ? `Start ${escapeHtml(formatPresetLabel(formTotal))} Timer` : "Start Timer"}</span>
          </button>
        </div>

        <div class="card">
          <div class="card-pad" style="padding-bottom:8px">
            <div class="card-title" style="margin-bottom:0">
              <span>Active Timers (${sortedTimers.length})</span>
            </div>
          </div>
          ${
            sortedTimers.length === 0
              ? `<div class="empty-state">
                   <ha-icon icon="mdi:timer-outline" style="--mdc-icon-size:44px;opacity:0.5"></ha-icon>
                   <h3>No running timers</h3>
                   <p>Pick a duration and notification channels on the left, then click <b>Start Timer</b>.</p>
                 </div>`
              : sortedTimers
                  .map((qt) => {
                    const remaining = qt.paused
                      ? qt.remaining_seconds
                      : Math.max(0, Math.round((new Date(qt.finishes_at).getTime() - Date.now()) / 1000));
                    const pct = Math.max(0, Math.min(100, (remaining / Math.max(1, qt.duration_seconds)) * 100));
                    const timerChannelNames = Array.isArray(qt.channel_ids) && qt.channel_ids.length > 0
                      ? qt.channel_ids.map((cid) => channelMap.get(cid)?.name).filter(Boolean)
                      : [];
                    return `
                    <div class="timer-card">
                      <div class="timer-top">
                        <div>
                          <div style="font-size:16px;font-weight:600">${escapeHtml(qt.label)}</div>
                          <div style="font-size:12px;color:var(--secondary-text-color)">
                            ${
                              qt.paused
                                ? "Paused"
                                : `Finishes at ${escapeHtml(formatIsoClock(qt.finishes_at, timeFmt))}`
                            }
                          </div>
                          ${
                            timerChannelNames.length > 0
                              ? `<div class="alarm-badges" style="margin-top:5px">
                                   ${timerChannelNames
                                     .map((cn) => `<span class="badge repeat">${escapeHtml(cn)}</span>`)
                                     .join("")}
                                 </div>`
                              : ""
                          }
                        </div>
                        <div class="timer-countdown"
                             ${!qt.paused ? `data-countdown-until="${escapeHtml(qt.finishes_at)}" data-duration="${qt.duration_seconds}" data-timer-id="${escapeHtml(qt.id)}"` : ""}>
                          ${escapeHtml(formatCountdown(remaining))}
                        </div>
                      </div>
                      <div class="timer-progress">
                        <div class="timer-progress-bar" data-progress-for="${escapeHtml(qt.id)}" style="width:${pct}%"></div>
                      </div>
                      <div class="timer-actions">
                        ${
                          qt.paused
                            ? `<button class="btn sm primary" data-action="resume-timer" data-timer-id="${escapeHtml(qt.id)}">
                                 <ha-icon icon="mdi:play" style="--mdc-icon-size:15px"></ha-icon> Resume
                               </button>`
                            : `<button class="btn sm" data-action="pause-timer" data-timer-id="${escapeHtml(qt.id)}">
                                 <ha-icon icon="mdi:pause" style="--mdc-icon-size:15px"></ha-icon> Pause
                               </button>`
                        }
                        <button class="btn sm" data-action="adjust-timer" data-timer-id="${escapeHtml(qt.id)}" data-delta="60">+1m</button>
                        <button class="btn sm" data-action="adjust-timer" data-timer-id="${escapeHtml(qt.id)}" data-delta="300">+5m</button>
                        <div class="spacer"></div>
                        <button class="btn sm danger-outline" data-action="cancel-timer" data-timer-id="${escapeHtml(qt.id)}">
                          <ha-icon icon="mdi:close" style="--mdc-icon-size:15px"></ha-icon> Cancel
                        </button>
                      </div>
                    </div>
                  `;
                  })
                  .join("")
          }
        </div>
      </div>
    `;
  }

  _renderNotificationsTab(channels) {
    const isAdmin = this._isAdmin();
    return `
      <div class="card">
        <div class="card-pad" style="border-bottom:1px solid var(--divider-color,rgba(255,255,255,0.08))">
          <div class="card-title" style="margin:0">
            <span>Notification Channels (${channels.length})</span>
            ${
              isAdmin
                ? `<button class="btn primary" data-action="open-create-channel">
                     <ha-icon icon="mdi:plus" style="--mdc-icon-size:18px"></ha-icon>
                     Add Channel
                   </button>`
                : ""
            }
          </div>
          <p class="help-text" style="margin:6px 0 0">
            ${
              isAdmin
                ? `Configure reusable speakers, announcements, repeating mobile alarms (with Stop &amp; Snooze), TTS, or any Home Assistant action.
            Channels with <b>Quick Toggle</b> appear at the top of the Alarms tab and as native HA <code>switch</code> entities.`
                : `Notification channels configured by a Home Assistant administrator. You can toggle or test existing channels here, but only administrators can add, edit, or delete channels.`
            }
          </p>
        </div>
        ${
          channels.length === 0
            ? `<div class="empty-state">
                 <ha-icon icon="mdi:bell-plus-outline" style="--mdc-icon-size:44px;opacity:0.5"></ha-icon>
                 <h3>No notification channels configured</h3>
                 <p>${
                   isAdmin
                     ? "Add your speakers, phones, or custom actions to start receiving alarm alerts."
                     : "Ask a Home Assistant administrator to configure notification channels."
                 }</p>
               </div>`
            : channels
                .map((ch) => {
                  let targetDesc = "";
                  if (ch.type === "notify_entity") {
                    const list = Array.isArray(ch.config?.entity_ids)
                      ? ch.config.entity_ids
                      : ch.config?.entity_id
                      ? [ch.config.entity_id]
                      : [];
                    if (list.length === 0) {
                      targetDesc = "No devices selected";
                    } else if (list.length <= 2) {
                      targetDesc = list.join(", ");
                    } else {
                      targetDesc = `${list.length} devices (${list.slice(0, 2).join(", ")} +${list.length - 2} more)`;
                    }
                  } else if (ch.type === "mobile_app") {
                    const rep = ch.config?.repeating !== false
                      ? ` · Repeats ${ch.config?.repeat_count || 20}x every ${ch.config?.repeat_interval || 5}s`
                      : " · Single alert";
                    const srv = String(ch.config?.service || "").replace(/^notify\./, "");
                    targetDesc = `notify.${srv}${rep}`;
                  } else if (ch.type === "tts") {
                    targetDesc = `${ch.config?.tts_entity_id || ""} → ${ch.config?.media_player_entity_id || ""}`;
                  } else if (ch.type === "custom_action") {
                    targetDesc = ch.config?.service || "";
                  }
                  return `
                  <div class="channel-item">
                    <div class="section-icon">
                      <ha-icon icon="${escapeHtml(ch.icon || "mdi:bell-ring")}"></ha-icon>
                    </div>
                    <div class="channel-main">
                      <div class="channel-name">${escapeHtml(ch.name)}</div>
                      <div class="channel-sub">
                        ${escapeHtml(channelTypeLabel(ch.type))}
                        ${targetDesc ? ` · <code>${escapeHtml(targetDesc)}</code>` : ""}
                      </div>
                      <div class="alarm-badges">
                        ${ch.is_default ? `<span class="badge repeat">Default</span>` : ""}
                        ${ch.show_quick_toggle ? `<span class="badge entity">Quick Toggle + HA Switch</span>` : ""}
                      </div>
                    </div>
                    <button class="btn sm" data-action="test-channel" data-channel-id="${escapeHtml(ch.id)}">
                      <ha-icon icon="mdi:bell-ring-outline" style="--mdc-icon-size:15px"></ha-icon>
                      Test
                    </button>
                    ${
                      isAdmin
                        ? `<button class="icon-btn" title="Edit channel" data-action="open-edit-channel" data-channel-id="${escapeHtml(ch.id)}">
                             <ha-icon icon="mdi:pencil-outline" style="--mdc-icon-size:20px"></ha-icon>
                           </button>`
                        : ""
                    }
                    <label class="switch">
                      <input type="checkbox" ${ch.enabled ? "checked" : ""}
                             data-change="toggle-channel" data-channel-id="${escapeHtml(ch.id)}">
                      <span class="slider"></span>
                    </label>
                  </div>
                `;
                })
                .join("")
        }
      </div>
    `;
  }

  _renderSettingsTab(settings) {
    const presetsCsv = (this._state?.quick_timer_presets || [])
      .map((s) => Number((s / 60).toFixed(2)))
      .join(", ");
    const about = this._state?.about || this._panel?.config || {};
    const appName = about.name || "MC Timers & Alarms";
    const version = about.version || "unknown";
    const docUrl = about.documentation || "";
    const issueUrl = about.issue_tracker || "";
    const secCount = (this._state?.sections || []).length;
    const almCount = (this._state?.alarms || []).length;
    const chCount = (this._state?.channels || []).length;

    return `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:18px;align-items:start">
        <div class="card card-pad">
          <div class="card-title">General Settings</div>
          <div style="display:flex;flex-direction:column;gap:14px">
            <div class="field">
              <label>Time Format</label>
              <select id="set-time-format">
                <option value="12h" ${settings.time_format !== "24h" ? "selected" : ""}>12-hour (1:30 PM)</option>
                <option value="24h" ${settings.time_format === "24h" ? "selected" : ""}>24-hour (13:30)</option>
              </select>
            </div>
            <div class="field">
              <label>Default Snooze Duration (minutes)</label>
              <input type="number" id="set-snooze-mins" min="1" max="120"
                     value="${Number(settings.default_snooze_minutes || 5)}">
            </div>
            <div class="field">
              <label>Quick Timer Presets (minutes, comma-separated)</label>
              <input type="text" id="set-presets" value="${escapeHtml(presetsCsv)}"
                     placeholder="1, 3, 5, 10, 15, 20, 30, 45, 60">
            </div>
            <label class="checkbox-row">
              <input type="checkbox" id="set-include-qt" ${settings.include_quick_timers_in_next_alarm !== false ? "checked" : ""}>
              <span>Include running Quick Timers in <code>sensor.mc_timers_next_alarm</code></span>
            </label>
            <button class="btn primary" data-action="save-settings">Save Settings</button>
          </div>
        </div>

        <div class="card card-pad">
          <div class="card-title">Import from Existing HA Helpers</div>
          <p class="help-text" style="margin-top:0">
            Import existing <code>input_datetime</code> / <code>input_boolean</code> helpers straight into any section without re-typing times.
          </p>
          <div style="display:flex;flex-direction:column;gap:10px;margin-top:12px">
            <button class="btn primary" data-action="open-import-helpers">
              <ha-icon icon="mdi:import" style="--mdc-icon-size:18px"></ha-icon>
              Import Selected input_datetime Helpers...
            </button>
          </div>

          <hr style="border:none;border-top:1px solid var(--divider-color,rgba(255,255,255,0.08));margin:20px 0">
          <div class="card-title" style="font-size:15px">Dashboard Badge Snippet</div>
          <p class="help-text" style="margin-top:0">
            Add a Next Alarm badge to any dashboard (also available per-section as <code>sensor.mc_timers_&lt;section&gt;_next_alarm</code>):
          </p>
          <div class="code-block">type: entity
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
          - unavailable</div>
        </div>

        <div class="card card-pad">
          <div class="card-title">
            <span>About</span>
            <span class="badge repeat" style="font-size:12px;padding:3px 9px">v${escapeHtml(version)}</span>
          </div>
          <div style="display:flex;flex-direction:column;gap:10px">
            <div style="font-size:15px;font-weight:600">${escapeHtml(appName)}</div>
            <div class="help-text">
              Version <code>v${escapeHtml(version)}</code>
            </div>
            <div class="alarm-badges">
              <span class="badge">${secCount} ${secCount === 1 ? "Section" : "Sections"}</span>
              <span class="badge">${almCount} ${almCount === 1 ? "Alarm" : "Alarms"}</span>
              <span class="badge">${chCount} ${chCount === 1 ? "Channel" : "Channels"}</span>
            </div>
            ${
              docUrl || issueUrl
                ? `<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px">
                     ${
                       docUrl
                         ? `<a class="btn sm" style="text-decoration:none" href="${escapeHtml(docUrl)}" target="_blank" rel="noopener noreferrer">
                              <ha-icon icon="mdi:book-open-variant" style="--mdc-icon-size:15px"></ha-icon>
                              Documentation
                            </a>`
                         : ""
                     }
                     ${
                       issueUrl
                         ? `<a class="btn sm" style="text-decoration:none" href="${escapeHtml(issueUrl)}" target="_blank" rel="noopener noreferrer">
                              <ha-icon icon="mdi:bug-outline" style="--mdc-icon-size:15px"></ha-icon>
                              Report an Issue
                            </a>`
                         : ""
                     }
                   </div>`
                : ""
            }
          </div>
        </div>
      </div>
    `;
  }

  // ------------------------------------------------------------------
  // Live 1s Countdown Updater (no DOM thrashing)
  // ------------------------------------------------------------------

  _updateLiveCountdowns() {
    const els = this.shadowRoot?.querySelectorAll("[data-countdown-until]");
    if (!els || els.length === 0) return;
    const now = Date.now();
    els.forEach((el) => {
      const iso = el.dataset.countdownUntil;
      if (!iso) return;
      const diff = Math.max(0, Math.round((new Date(iso).getTime() - now) / 1000));
      el.textContent = formatCountdown(diff);
      const timerId = el.dataset.timerId;
      const dur = Number(el.dataset.duration || 0);
      if (timerId && dur > 0) {
        const bar = this.shadowRoot.querySelector(`[data-progress-for="${timerId}"]`);
        if (bar) {
          bar.style.width = `${Math.max(0, Math.min(100, (diff / dur) * 100))}%`;
        }
      }
    });
  }

  // ------------------------------------------------------------------
  // Modals
  // ------------------------------------------------------------------

  _closeModal() {
    this._modal = null;
    const root = this.shadowRoot.getElementById("modal-root");
    if (root) root.innerHTML = "";
  }

  _renderTimePicker(prefix, hhmm = "12:00", onChangeAction = "") {
    const fmt = this._state?.settings?.time_format || "12h";
    const [rawH, rawM] = String(hhmm || "12:00").split(":").map(Number);
    const h24 = Number.isFinite(rawH) ? Math.max(0, Math.min(23, rawH)) : 12;
    const min = Number.isFinite(rawM) ? Math.max(0, Math.min(59, rawM)) : 0;
    const norm24 = `${String(h24).padStart(2, "0")}:${String(min).padStart(2, "0")}`;

    if (fmt === "24h") {
      const attrs = onChangeAction
        ? `data-input="${escapeHtml(onChangeAction)}" data-change="${escapeHtml(onChangeAction)}"`
        : "";
      return `<input type="time" id="${escapeHtml(prefix)}" value="${norm24}" ${attrs}>`;
    }

    const period = h24 >= 12 ? "PM" : "AM";
    const h12 = h24 % 12 === 0 ? 12 : h24 % 12;
    const changeAttr = onChangeAction ? `data-change="${escapeHtml(onChangeAction)}"` : "";
    const hours = Array.from({ length: 12 }, (_, i) => i + 1);
    const mins = Array.from({ length: 60 }, (_, i) => i);

    return `
      <div class="time-picker-12h">
        <select id="${escapeHtml(prefix)}-hour" aria-label="Hour" ${changeAttr}>
          ${hours
            .map(
              (h) => `<option value="${h}" ${h === h12 ? "selected" : ""}>${h}</option>`
            )
            .join("")}
        </select>
        <span class="time-picker-sep">:</span>
        <select id="${escapeHtml(prefix)}-minute" aria-label="Minute" ${changeAttr}>
          ${mins
            .map(
              (m) =>
                `<option value="${m}" ${m === min ? "selected" : ""}>${String(m).padStart(2, "0")}</option>`
            )
            .join("")}
        </select>
        <input type="hidden" id="${escapeHtml(prefix)}-ampm" value="${period}">
        <div class="ampm-toggle" role="group" aria-label="AM or PM">
          <button type="button" class="ampm-btn ${period === "AM" ? "active" : ""}"
                  data-action="select-ampm" data-prefix="${escapeHtml(prefix)}"
                  data-period="AM" data-on-change="${escapeHtml(onChangeAction)}">AM</button>
          <button type="button" class="ampm-btn ${period === "PM" ? "active" : ""}"
                  data-action="select-ampm" data-prefix="${escapeHtml(prefix)}"
                  data-period="PM" data-on-change="${escapeHtml(onChangeAction)}">PM</button>
        </div>
      </div>
    `;
  }

  _readTimePicker(prefix) {
    const fmt = this._state?.settings?.time_format || "12h";
    if (fmt === "24h") {
      return this.shadowRoot.getElementById(prefix)?.value || "";
    }
    const h12El = this.shadowRoot.getElementById(`${prefix}-hour`);
    const minEl = this.shadowRoot.getElementById(`${prefix}-minute`);
    const ampmEl = this.shadowRoot.getElementById(`${prefix}-ampm`);
    if (!h12El || !minEl || !ampmEl) return "";
    const h12 = Number(h12El.value);
    const min = Number(minEl.value);
    const period = ampmEl.value === "PM" ? "PM" : "AM";
    if (!Number.isFinite(h12) || !Number.isFinite(min)) return "";
    const h24 = (h12 % 12) + (period === "PM" ? 12 : 0);
    return `${String(h24).padStart(2, "0")}:${String(min).padStart(2, "0")}`;
  }

  _openSectionModal(section) {
    this._modal = { type: "section", section };
    const isEdit = Boolean(section);
    const channels = this._state?.channels || [];
    const selectedIcon = section?.icon || "mdi:alarm";
    const selectedColor = section?.color || "#3b82f6";
    const selectedSortBy = section?.sort_by || "time_asc";
    const selectedChannels = new Set(section?.channel_ids || []);

    const root = this.shadowRoot.getElementById("modal-root");
    root.innerHTML = `
      <div class="modal-backdrop" data-action="close-modal">
        <div class="modal" role="dialog">
          <div class="modal-header">
            <h2>${isEdit ? "Edit Section" : "New Alarm Section"}</h2>
            <button class="icon-btn" data-action="close-modal">
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
          <div class="modal-body">
            <div class="field">
              <label>Section Name</label>
              <input type="text" id="sec-name" value="${escapeHtml(section?.name || "")}"
                     placeholder="e.g. Morning Routine, Workday, Medication">
            </div>
            <div class="field">
              <label>Icon (MDI)</label>
              <input type="text" id="modal-icon-input" value="${escapeHtml(selectedIcon)}" placeholder="mdi:alarm">
              <div class="icon-picker" style="margin-top:6px">
                ${SECTION_ICON_PRESETS.map(
                  (ic) => `
                  <button type="button" class="icon-choice ${ic === selectedIcon ? "selected" : ""}"
                          data-action="select-icon" data-icon="${ic}" title="${ic}">
                    <ha-icon icon="${ic}" style="--mdc-icon-size:20px"></ha-icon>
                  </button>
                `
                ).join("")}
              </div>
            </div>
            <div class="field">
              <label>Accent Color</label>
              <input type="hidden" id="modal-color-input" value="${escapeHtml(selectedColor)}">
              <div class="color-picker">
                ${SECTION_COLOR_PRESETS.map(
                  (col) => `
                  <button type="button" class="color-swatch ${col === selectedColor ? "selected" : ""}"
                          style="background:${col}" data-action="select-color" data-color="${col}"></button>
                `
                ).join("")}
              </div>
            </div>
            <div class="field">
              <label>Sort Alarms By</label>
              <select id="sec-sort-by">
                <option value="time_asc" ${selectedSortBy === "time_asc" ? "selected" : ""}>Time — Ascending (Earliest → Latest)</option>
                <option value="time_desc" ${selectedSortBy === "time_desc" ? "selected" : ""}>Time — Descending (Latest → Earliest)</option>
                <option value="name_asc" ${selectedSortBy === "name_asc" ? "selected" : ""}>Name — Ascending (A → Z)</option>
                <option value="name_desc" ${selectedSortBy === "name_desc" ? "selected" : ""}>Name — Descending (Z → A)</option>
              </select>
            </div>
            <div class="field">
              <label>Notes (optional)</label>
              <input type="text" id="sec-notes" value="${escapeHtml(section?.notes || "")}"
                     placeholder="Optional description">
            </div>
            ${
              channels.length > 0
                ? `<div class="field">
                     <label>Notification Channels (leave all unchecked to use Defaults)</label>
                     <div style="display:flex;flex-direction:column;gap:6px;margin-top:4px">
                       ${channels
                         .map(
                           (c) => `
                         <label class="checkbox-row">
                           <input type="checkbox" class="sec-channel-cb" value="${escapeHtml(c.id)}"
                                  ${selectedChannels.has(c.id) ? "checked" : ""}>
                           <span>${escapeHtml(c.name)} <span class="help-text">(${escapeHtml(channelTypeLabel(c.type))})</span></span>
                         </label>
                       `
                         )
                         .join("")}
                     </div>
                   </div>`
                : ""
            }
          </div>
          <div class="modal-footer">
            ${
              isEdit
                ? `<div class="left-slot">
                     <button class="btn danger-outline" data-action="delete-section">Delete Section</button>
                   </div>`
                : ""
            }
            <button class="btn" data-action="close-modal">Cancel</button>
            <button class="btn primary" data-action="save-section">${isEdit ? "Save Changes" : "Create Section"}</button>
          </div>
        </div>
      </div>
    `;
  }

  async _submitSectionModal() {
    const name = toTitleCase(this.shadowRoot.getElementById("sec-name")?.value || "");
    if (!name) {
      this._showToast("Please enter a section name", true);
      return;
    }
    const icon = this.shadowRoot.getElementById("modal-icon-input")?.value.trim() || "mdi:alarm";
    const color = this.shadowRoot.getElementById("modal-color-input")?.value.trim() || "";
    const sort_by = this.shadowRoot.getElementById("sec-sort-by")?.value || "time_asc";
    const notes = this.shadowRoot.getElementById("sec-notes")?.value.trim() || "";
    const channel_ids = Array.from(
      this.shadowRoot.querySelectorAll(".sec-channel-cb:checked")
    ).map((el) => el.value);

    if (this._modal?.section) {
      await this._callWS(`${DOMAIN}/section/update`, {
        section_id: this._modal.section.id,
        name,
        icon,
        color,
        sort_by,
        notes,
        channel_ids,
      });
      this._showToast("Section updated");
    } else {
      await this._callWS(`${DOMAIN}/section/create`, {
        name,
        icon,
        color,
        sort_by,
        notes,
        channel_ids,
      });
      this._showToast(`Created section "${name}"`);
    }
    this._closeModal();
  }

  async _deleteSectionFromModal() {
    const sec = this._modal?.section;
    if (!sec) return;
    if (!window.confirm(`Delete section "${sec.name}" and all its alarms?`)) return;
    await this._callWS(`${DOMAIN}/section/delete`, { section_id: sec.id });
    this._showToast(`Deleted "${sec.name}"`);
    this._closeModal();
  }

  _openAlarmModal(sectionId, alarm) {
    this._modal = { type: "alarm", sectionId, alarm };
    const isEdit = Boolean(alarm);
    const sections = this._state?.sections || [];
    const section = sections.find((s) => s.id === sectionId);
    const channels = this._state?.channels || [];
    const selectedDays = new Set(alarm?.days || []);
    const overridesChannels = alarm?.channel_ids !== null && alarm?.channel_ids !== undefined;
    const selectedChannels = new Set(alarm?.channel_ids || []);
    const isAnchor = Boolean(isEdit && section?.anchor_alarm_id === alarm.id);

    const root = this.shadowRoot.getElementById("modal-root");
    root.innerHTML = `
      <div class="modal-backdrop" data-action="close-modal">
        <div class="modal" role="dialog">
          <div class="modal-header">
            <h2>${isEdit ? "Edit Alarm" : "Add Alarm"}</h2>
            <button class="icon-btn" data-action="close-modal">
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
          <div class="modal-body">
            <div class="field">
              <label>Alarm Name</label>
              <input type="text" id="alm-name" value="${escapeHtml(alarm?.name || "")}"
                     placeholder="e.g. Wake Up, Take Medication, Leave House">
            </div>
            <div class="field-row">
              <div class="field">
                <label>Time</label>
                ${this._renderTimePicker("alm-time", alarm?.time || "12:00", "alarm-time-edited")}
              </div>
              <div class="field">
                <label>Section</label>
                <select id="alm-section">
                  ${sections
                    .map(
                      (s) => `
                    <option value="${escapeHtml(s.id)}" ${s.id === sectionId ? "selected" : ""}>
                      ${escapeHtml(s.name)}
                    </option>
                  `
                    )
                    .join("")}
                </select>
              </div>
            </div>

            <div class="field">
              <label>Repeat Days (leave all unselected for One-Shot auto-disarm)</label>
              <div class="day-pills">
                ${DAY_LABELS.map(
                  (lbl, idx) => `
                  <button type="button" class="day-pill ${selectedDays.has(idx) ? "selected" : ""}"
                          data-action="toggle-day-pill" data-day="${idx}">
                    ${lbl}
                  </button>
                `
                ).join("")}
              </div>
            </div>

            <div class="field">
              <label>Notes / Instructions (optional)</label>
              <input type="text" id="alm-notes" value="${escapeHtml(alarm?.notes || "")}"
                     placeholder="Optional reminder notes">
            </div>

            <div class="field-row">
              <div class="field">
                <label>Custom Alert Message (optional)</label>
                <input type="text" id="alm-custom-msg" value="${escapeHtml(alarm?.custom_message || "")}"
                       placeholder="Defaults to alarm name">
              </div>
              <div class="field">
                <label>Snooze Override (min)</label>
                <input type="number" id="alm-snooze" min="1" max="120"
                       value="${alarm?.snooze_minutes ?? ""}" placeholder="Global default">
              </div>
            </div>

            <label class="checkbox-row">
              <input type="checkbox" id="alm-enabled" ${isEdit ? (alarm.enabled ? "checked" : "") : "checked"}>
              <span>Armed (enabled)</span>
            </label>

            <label class="checkbox-row">
              <input type="checkbox" id="alm-expose" ${alarm?.expose_entity ? "checked" : ""}>
              <span>Expose as dedicated Home Assistant <code>switch</code> entity</span>
            </label>

            <label class="checkbox-row">
              <input type="checkbox" id="alm-anchor" ${isAnchor ? "checked" : ""}>
              <span>Use as this section's <b>Target Time Anchor</b> (e.g. "Leave House")</span>
            </label>

            ${
              channels.length > 0
                ? `<div class="field">
                     <label class="checkbox-row" style="text-transform:none;color:var(--primary-text-color)">
                       <input type="checkbox" id="alm-override-channels"
                              data-change="alarm-override-channels-toggle"
                              ${overridesChannels ? "checked" : ""}>
                       <span>Override section notification channels for this alarm</span>
                     </label>
                     <div id="alarm-channels-box" style="display:${overridesChannels ? "flex" : "none"};flex-direction:column;gap:6px;padding-left:26px;margin-top:6px">
                       ${channels
                         .map(
                           (c) => `
                         <label class="checkbox-row">
                           <input type="checkbox" class="alm-channel-cb" value="${escapeHtml(c.id)}"
                                  ${selectedChannels.has(c.id) ? "checked" : ""}>
                           <span>${escapeHtml(c.name)}</span>
                         </label>
                       `
                         )
                         .join("")}
                     </div>
                   </div>`
                : ""
            }
          </div>
          <div class="modal-footer">
            ${
              isEdit
                ? `<div class="left-slot">
                     <button class="btn danger-outline" data-action="delete-alarm">Delete</button>
                     <button class="btn" data-action="test-alarm" title="Trigger this alarm right now">Test</button>
                   </div>`
                : ""
            }
            <button class="btn" data-action="close-modal">Cancel</button>
            <button class="btn primary" data-action="save-alarm">${isEdit ? "Save" : "Add Alarm"}</button>
          </div>
        </div>
      </div>
    `;
  }

  async _submitAlarmModal() {
    const name = toTitleCase(this.shadowRoot.getElementById("alm-name")?.value || "");
    const time = this._readTimePicker("alm-time");
    const section_id = this.shadowRoot.getElementById("alm-section")?.value;
    if (!name || !time) {
      this._showToast("Name and time are required", true);
      return;
    }

    const days = Array.from(this.shadowRoot.querySelectorAll(".day-pill.selected")).map((el) =>
      Number(el.dataset.day)
    );
    const notes = this.shadowRoot.getElementById("alm-notes")?.value.trim() || "";
    const custom_message = toTitleCase(
      this.shadowRoot.getElementById("alm-custom-msg")?.value || ""
    );
    const rawSnooze = this.shadowRoot.getElementById("alm-snooze")?.value;
    const snooze_minutes = rawSnooze ? Number(rawSnooze) : null;
    const enabled = Boolean(this.shadowRoot.getElementById("alm-enabled")?.checked);
    const expose_entity = Boolean(this.shadowRoot.getElementById("alm-expose")?.checked);
    const setAnchor = Boolean(this.shadowRoot.getElementById("alm-anchor")?.checked);

    const overrideEl = this.shadowRoot.getElementById("alm-override-channels");
    let channel_ids = null;
    if (overrideEl?.checked) {
      channel_ids = Array.from(this.shadowRoot.querySelectorAll(".alm-channel-cb:checked")).map(
        (el) => el.value
      );
    }

    let savedAlarm;
    if (this._modal?.alarm) {
      savedAlarm = await this._callWS(`${DOMAIN}/alarm/update`, {
        alarm_id: this._modal.alarm.id,
        section_id,
        name,
        time,
        enabled,
        days,
        notes,
        custom_message,
        snooze_minutes,
        expose_entity,
        channel_ids,
      });
      this._showToast("Alarm updated");
    } else {
      savedAlarm = await this._callWS(`${DOMAIN}/alarm/create`, {
        section_id,
        name,
        time,
        enabled,
        days,
        notes,
        custom_message,
        snooze_minutes,
        expose_entity,
        channel_ids,
      });
      this._showToast(`Added "${name}"`);
    }

    const sec = this._state?.sections?.find((s) => s.id === section_id);
    if (setAnchor && savedAlarm?.id) {
      await this._callWS(`${DOMAIN}/section/update`, {
        section_id,
        anchor_alarm_id: savedAlarm.id,
      });
    } else if (!setAnchor && sec?.anchor_alarm_id === savedAlarm?.id) {
      await this._callWS(`${DOMAIN}/section/update`, {
        section_id,
        anchor_alarm_id: null,
      });
    }

    this._closeModal();
  }

  async _deleteAlarmFromModal() {
    const alarm = this._modal?.alarm;
    if (!alarm) return;
    if (!window.confirm(`Delete alarm "${alarm.name}"?`)) return;
    await this._callWS(`${DOMAIN}/alarm/delete`, { alarm_id: alarm.id });
    this._showToast(`Deleted "${alarm.name}"`);
    this._closeModal();
  }

  _openShiftModal(sectionId) {
    const sec = this._state?.sections?.find((s) => s.id === sectionId);
    if (!sec) return;
    const secAlarms = (this._state?.alarms || [])
      .filter((a) => a.section_id === sectionId)
      .sort((a, b) => timeToMinutes(a.time) - timeToMinutes(b.time));
    if (secAlarms.length === 0) return;

    const anchor =
      secAlarms.find((a) => a.id === sec.anchor_alarm_id) || secAlarms[secAlarms.length - 1];

    this._modal = { type: "shift", sectionId, secAlarms };

    const root = this.shadowRoot.getElementById("modal-root");
    root.innerHTML = `
      <div class="modal-backdrop" data-action="close-modal">
        <div class="modal" role="dialog">
          <div class="modal-header">
            <h2>Target Time &amp; Shift — ${escapeHtml(sec.name)}</h2>
            <button class="icon-btn" data-action="close-modal">
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
          <div class="modal-body">
            <div style="font-size:14px;font-weight:600">Set Target Time (shifts entire section together)</div>
            <div class="field-row">
              <div class="field">
                <label>Anchor Alarm</label>
                <select id="shift-anchor-select" data-change="shift-preview-update">
                  ${secAlarms
                    .map(
                      (a) => `
                    <option value="${escapeHtml(a.id)}" ${a.id === anchor.id ? "selected" : ""}>
                      ${escapeHtml(a.name)} (${escapeHtml(formatTimeDisplay(a.time, this._state.settings?.time_format))})
                    </option>
                  `
                    )
                    .join("")}
                </select>
              </div>
              <div class="field">
                <label>New Target Time</label>
                ${this._renderTimePicker("shift-target-time", anchor.time, "shift-preview-update")}
              </div>
            </div>
            <div id="shift-preview-box" class="preview-box"></div>
            <button class="btn primary" data-action="apply-target-time">
              <ha-icon icon="mdi:clock-check-outline" style="--mdc-icon-size:18px"></ha-icon>
              Apply Target Time
            </button>

            <hr style="border:none;border-top:1px solid var(--divider-color,rgba(255,255,255,0.08));margin:6px 0">
            <div style="font-size:14px;font-weight:600">Quick Shift All Alarms</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              ${[-60, -30, -15, -5, 5, 15, 30, 60]
                .map(
                  (d) => `
                <button class="btn sm" data-action="apply-quick-shift" data-delta="${d}">
                  ${d > 0 ? `+${d}m` : `${d}m`}
                </button>
              `
                )
                .join("")}
            </div>
            <div style="display:flex;gap:8px;align-items:flex-end">
              <div class="field" style="flex:1">
                <label>Custom Shift (minutes, negative = earlier)</label>
                <input type="number" id="shift-custom-minutes" placeholder="e.g. 20 or -15">
              </div>
              <button class="btn" data-action="apply-custom-shift">Shift</button>
            </div>
          </div>
          <div class="modal-footer">
            <button class="btn" data-action="close-modal">Close</button>
          </div>
        </div>
      </div>
    `;
    this._updateShiftPreview();
  }

  _updateShiftPreview() {
    if (this._modal?.type !== "shift") return;
    const box = this.shadowRoot.getElementById("shift-preview-box");
    const anchorId = this.shadowRoot.getElementById("shift-anchor-select")?.value;
    const targetTime = this._readTimePicker("shift-target-time");
    if (!box || !targetTime) return;

    const secAlarms = this._modal.secAlarms || [];
    const anchor = secAlarms.find((a) => a.id === anchorId) || secAlarms[secAlarms.length - 1];
    if (!anchor) return;

    let delta = timeToMinutes(targetTime) - timeToMinutes(anchor.time);
    if (delta > 720) delta -= 1440;
    if (delta < -720) delta += 1440;

    const fmt = this._state?.settings?.time_format || "12h";
    const sign = delta > 0 ? "+" : "";
    const summary =
      delta === 0
        ? `<div class="help-text">Choose a different target time to preview the shift.</div>`
        : `<div style="font-weight:600;margin-bottom:6px;color:var(--primary-color)">
             Delta: ${sign}${delta} min (${secAlarms.length} alarms)
           </div>`;

    box.innerHTML =
      summary +
      secAlarms
        .map((a) => {
          const newT = minutesToTime(timeToMinutes(a.time) + delta);
          return `
            <div class="preview-row">
              <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escapeHtml(a.name)}</span>
              <span style="font-variant-numeric:tabular-nums;white-space:nowrap">
                ${escapeHtml(formatTimeDisplay(a.time, fmt))} → <b>${escapeHtml(formatTimeDisplay(newT, fmt))}</b>
              </span>
            </div>
          `;
        })
        .join("");
  }

  _openChannelModal(channel) {
    this._modal = { type: "channel", channel };
    const isEdit = Boolean(channel);
    const chType = channel?.type || "mobile_app";

    const root = this.shadowRoot.getElementById("modal-root");
    root.innerHTML = `
      <div class="modal-backdrop" data-action="close-modal">
        <div class="modal" role="dialog">
          <div class="modal-header">
            <h2>${isEdit ? "Edit Notification Channel" : "Add Notification Channel"}</h2>
            <button class="icon-btn" data-action="close-modal">
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
          <div class="modal-body">
            <div class="field-row">
              <div class="field">
                <label>Channel Name</label>
                <input type="text" id="ch-name" value="${escapeHtml(channel?.name || "")}"
                       placeholder="e.g. My Phone, Alexa Announce">
              </div>
              <div class="field">
                <label>Channel Type</label>
                <select id="ch-type" data-change="channel-type-changed">
                  <option value="mobile_app" ${chType === "mobile_app" ? "selected" : ""}>Mobile App Alarm (Repeating)</option>
                  <option value="notify_entity" ${chType === "notify_entity" ? "selected" : ""}>Announce / Notify Entity</option>
                  <option value="tts" ${chType === "tts" ? "selected" : ""}>Text-to-Speech (TTS)</option>
                  <option value="custom_action" ${chType === "custom_action" ? "selected" : ""}>Custom HA Action / Script</option>
                </select>
              </div>
            </div>

            <div class="field">
              <label>Icon (MDI)</label>
              <input type="text" id="ch-icon" value="${escapeHtml(channel?.icon || (chType === "mobile_app" ? "mdi:cellphone-sound" : "mdi:bullhorn"))}">
            </div>

            <div id="ch-type-fields" style="display:flex;flex-direction:column;gap:12px"></div>

            <label class="checkbox-row">
              <input type="checkbox" id="ch-enabled" ${isEdit ? (channel.enabled ? "checked" : "") : "checked"}>
              <span>Enabled</span>
            </label>
            <label class="checkbox-row">
              <input type="checkbox" id="ch-default" ${isEdit ? (channel.is_default ? "checked" : "") : "checked"}>
              <span>Default channel (used automatically by sections without custom overrides)</span>
            </label>
            <label class="checkbox-row">
              <input type="checkbox" id="ch-quick-toggle" ${isEdit ? (channel.show_quick_toggle ? "checked" : "") : "checked"}>
              <span>Show quick on/off toggle in Alarms bar &amp; expose as HA <code>switch</code></span>
            </label>
          </div>
          <div class="modal-footer">
            ${
              isEdit
                ? `<div class="left-slot">
                     <button class="btn danger-outline" data-action="delete-channel">Delete</button>
                   </div>`
                : ""
            }
            <button class="btn" data-action="close-modal">Cancel</button>
            <button class="btn primary" data-action="save-channel">${isEdit ? "Save" : "Create Channel"}</button>
          </div>
        </div>
      </div>
    `;

    this._renderChannelTypeFields(chType, channel?.config || {});
  }

  _renderChannelTypeFields(chType, cfg) {
    const container = this.shadowRoot.getElementById("ch-type-fields");
    if (!container) return;
    const targets = this._targets || {};

    if (chType === "mobile_app") {
      const notifyEntities = (targets.notify_entities || []).filter(
        (e) => e.entity_id !== "notify.everywhere_announce"
      );
      const notifyServices = targets.all_notify_services || targets.mobile_services || [];
      const currentRaw = String(cfg.service || "").trim();
      const currentSlug = currentRaw.replace(/^notify\./, "");
      const currentEntityId = currentSlug ? `notify.${currentSlug}` : "";

      const entitySlugs = new Set(notifyEntities.map((e) => e.entity_id.replace(/^notify\./, "")));
      const serviceSlugs = new Set(notifyServices);
      const hasOption = Boolean(
        currentSlug && (entitySlugs.has(currentSlug) || serviceSlugs.has(currentSlug))
      );

      container.innerHTML = `
        <div class="field">
          <label>Notify Target (Entity or Mobile Service)</label>
          ${
            notifyEntities.length > 0 || notifyServices.length > 0
              ? `<select id="ch-cfg-service">
                   ${
                     notifyEntities.length > 0
                       ? `<optgroup label="Notify Entities (notify.*)">
                            ${notifyEntities
                              .map((e) => {
                                const slug = e.entity_id.replace(/^notify\./, "");
                                return `<option value="${escapeHtml(e.entity_id)}" ${slug === currentSlug ? "selected" : ""}>${escapeHtml(e.name)} (${escapeHtml(e.entity_id)})</option>`;
                              })
                              .join("")}
                          </optgroup>`
                       : ""
                   }
                   ${
                     notifyServices.length > 0
                       ? `<optgroup label="Mobile App / Notify Services (Alarm Stream + Stop/Snooze)">
                            ${notifyServices
                              .map(
                                (s) =>
                                  `<option value="${escapeHtml(s)}" ${s === currentSlug && !entitySlugs.has(s) ? "selected" : ""}>notify.${escapeHtml(s)}</option>`
                              )
                              .join("")}
                          </optgroup>`
                       : ""
                   }
                   ${
                     currentSlug && !hasOption
                       ? `<option value="${escapeHtml(currentEntityId)}" selected>${escapeHtml(currentEntityId)}</option>`
                       : ""
                   }
                 </select>`
              : `<input type="text" id="ch-cfg-service" value="${escapeHtml(currentEntityId)}" placeholder="notify.my_phone">`
          }
          <span class="help-text">Choose any <code>notify.*</code> entity or <code>notify.mobile_app_*</code> service. Mobile app services also support Android Alarm Stream, Stop/Snooze buttons, and auto-clear.</span>
        </div>
        <div class="field-row">
          <div class="field">
            <label>Title Template</label>
            <input type="text" id="ch-cfg-title" value="${escapeHtml(cfg.title_template || "⏰ {section}")}">
          </div>
          <div class="field">
            <label>Message Template</label>
            <input type="text" id="ch-cfg-message" value="${escapeHtml(cfg.message_template || "{message}")}">
          </div>
        </div>
        <label class="checkbox-row">
          <input type="checkbox" id="ch-cfg-repeating" data-change="toggle-repeat-fields" ${cfg.repeating !== false ? "checked" : ""}>
          <span>Repeat alarm notification until stopped (uncheck for a single non-repeating alert)</span>
        </label>
        <div id="ch-repeat-options-box" style="display:${cfg.repeating !== false ? "flex" : "none"};flex-direction:column;gap:10px;padding-left:26px">
          <div class="field-row">
            <div class="field">
              <label>Max Repeats</label>
              <input type="number" id="ch-cfg-repeat-count" min="1" max="120" value="${Number(cfg.repeat_count || 20)}">
            </div>
            <div class="field">
              <label>Repeat Interval (seconds)</label>
              <input type="number" id="ch-cfg-repeat-interval" min="2" max="60" value="${Number(cfg.repeat_interval || 5)}">
            </div>
          </div>
          <label class="checkbox-row">
            <input type="checkbox" id="ch-cfg-stop-on-dismiss" ${cfg.stop_on_dismiss !== false ? "checked" : ""}>
            <span>Stop ringing when notification is swiped away / dismissed (Android &amp; Watch)</span>
          </label>
          <label class="checkbox-row">
            <input type="checkbox" id="ch-cfg-snooze-btn" ${cfg.include_snooze !== false ? "checked" : ""}>
            <span>Include Snooze button alongside Stop Alarm</span>
          </label>
        </div>
        <label class="checkbox-row">
          <input type="checkbox" id="ch-cfg-android-stream" ${cfg.android_alarm_stream !== false ? "checked" : ""}>
          <span>Android Alarm Stream (high priority, bypasses silent)</span>
        </label>
        <label class="checkbox-row">
          <input type="checkbox" id="ch-cfg-persistent" ${cfg.persistent ? "checked" : ""}>
          <span>Persistent notification (cannot be swiped away; leave off for watch swipe-to-stop)</span>
        </label>
        <label class="checkbox-row">
          <input type="checkbox" id="ch-cfg-ios-critical" ${cfg.ios_critical ? "checked" : ""}>
          <span>iOS Critical Alert Sound</span>
        </label>
      `;
    } else if (chType === "notify_entity") {
      const discovered = (targets.notify_entities || []).filter(
        (e) => e.entity_id !== "notify.everywhere_announce"
      );
      const savedIds = (
        Array.isArray(cfg.entity_ids)
          ? cfg.entity_ids
          : cfg.entity_id
          ? [cfg.entity_id]
          : []
      ).filter((eid) => eid && eid !== "notify.everywhere_announce");
      const selectedSet = new Set(savedIds);

      // Include any saved IDs not in discovery so they stay visible and checkable
      const discoveredSet = new Set(discovered.map((e) => e.entity_id));
      const allEntries = [
        ...discovered,
        ...savedIds
          .filter((eid) => !discoveredSet.has(eid))
          .map((eid) => ({ entity_id: eid, name: eid, state: "unknown" })),
      ];

      container.innerHTML = `
        <div class="field">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
            <label style="margin:0">Alexa / Notify Entities (sent individually so offline devices don't block others)</label>
            ${
              allEntries.length > 0
                ? `<div style="display:flex;gap:6px">
                     <button type="button" class="btn sm" data-action="notify-entities-select-all">Select All</button>
                     <button type="button" class="btn sm" data-action="notify-entities-clear">Clear</button>
                   </div>`
                : ""
            }
          </div>
          ${
            allEntries.length > 0
              ? `<div class="preview-box" style="max-height:210px;display:flex;flex-direction:column;gap:6px">
                   ${allEntries
                     .map(
                       (e) => `
                     <label class="checkbox-row" style="padding:3px 0">
                       <input type="checkbox" class="ch-notify-entity-cb" value="${escapeHtml(e.entity_id)}"
                              ${selectedSet.has(e.entity_id) ? "checked" : ""}>
                       <span style="flex:1;min-width:0">
                         ${escapeHtml(e.name)}
                         <span class="help-text">(${escapeHtml(e.entity_id)})</span>
                         ${e.state === "unavailable" ? `<span class="badge anchor" style="margin-left:4px">Offline</span>` : ""}
                       </span>
                     </label>
                   `
                     )
                     .join("")}
                 </div>`
              : `<div class="help-text">No individual notify entities discovered yet. Add entity IDs below.</div>`
          }
          <input type="text" id="ch-cfg-extra-entities" value=""
                 placeholder="Optional extra entity IDs (comma-separated, e.g. notify.kitchen_echo_announce)"
                 style="margin-top:6px">
        </div>
        <div class="field">
          <label>Message Template</label>
          <input type="text" id="ch-cfg-message" value="${escapeHtml(cfg.message_template || "Alert: {name}")}">
          <span class="help-text">Placeholders: <code>{name}</code>, <code>{message}</code>, <code>{section}</code>, <code>{time}</code></span>
        </div>
        <div class="field">
          <label>Title Template (optional)</label>
          <input type="text" id="ch-cfg-title" value="${escapeHtml(cfg.title_template || "")}" placeholder="Optional">
        </div>
      `;
    } else if (chType === "tts") {
      const ttsEntities = targets.tts_entities || [];
      const players = targets.media_players || [];
      container.innerHTML = `
        <div class="field-row">
          <div class="field">
            <label>TTS Entity</label>
            ${
              ttsEntities.length > 0
                ? `<select id="ch-cfg-tts">
                     ${ttsEntities
                       .map(
                         (e) => `
                       <option value="${escapeHtml(e.entity_id)}" ${e.entity_id === cfg.tts_entity_id ? "selected" : ""}>
                         ${escapeHtml(e.name)}
                       </option>
                     `
                       )
                       .join("")}
                   </select>`
                : `<input type="text" id="ch-cfg-tts" value="${escapeHtml(cfg.tts_entity_id || "")}" placeholder="tts.google_en_com">`
            }
          </div>
          <div class="field">
            <label>Media Player</label>
            ${
              players.length > 0
                ? `<select id="ch-cfg-player">
                     ${players
                       .map(
                         (e) => `
                       <option value="${escapeHtml(e.entity_id)}" ${e.entity_id === cfg.media_player_entity_id ? "selected" : ""}>
                         ${escapeHtml(e.name)}
                       </option>
                     `
                       )
                       .join("")}
                   </select>`
                : `<input type="text" id="ch-cfg-player" value="${escapeHtml(cfg.media_player_entity_id || "")}" placeholder="media_player.kitchen">`
            }
          </div>
        </div>
        <div class="field">
          <label>Spoken Message Template</label>
          <input type="text" id="ch-cfg-message" value="${escapeHtml(cfg.message_template || "{section} alert: {message}")}">
        </div>
      `;
    } else if (chType === "custom_action") {
      const jsonData =
        cfg.data && Object.keys(cfg.data).length > 0
          ? JSON.stringify(cfg.data, null, 2)
          : '{\n  "message": "{message}"\n}';
      container.innerHTML = `
        <div class="field">
          <label>Service (domain.service)</label>
          <input type="text" id="ch-cfg-custom-service" value="${escapeHtml(cfg.service || "")}"
                 placeholder="e.g. script.kitchen_alarm_flash or light.turn_on">
        </div>
        <div class="field">
          <label>Service Data (JSON, supports {name}, {section}, {time}, {message})</label>
          <textarea id="ch-cfg-custom-data">${escapeHtml(jsonData)}</textarea>
        </div>
      `;
    }
  }

  async _submitChannelModal() {
    const name = this.shadowRoot.getElementById("ch-name")?.value.trim();
    const channel_type = this.shadowRoot.getElementById("ch-type")?.value;
    const icon = this.shadowRoot.getElementById("ch-icon")?.value.trim() || "mdi:bell-ring";
    const enabled = Boolean(this.shadowRoot.getElementById("ch-enabled")?.checked);
    const is_default = Boolean(this.shadowRoot.getElementById("ch-default")?.checked);
    const show_quick_toggle = Boolean(this.shadowRoot.getElementById("ch-quick-toggle")?.checked);

    if (!name) {
      this._showToast("Channel name is required", true);
      return;
    }

    let config = {};
    if (channel_type === "mobile_app") {
      const service = this.shadowRoot.getElementById("ch-cfg-service")?.value.trim();
      if (!service) {
        this._showToast("Mobile service is required", true);
        return;
      }
      config = {
        service,
        title_template: this.shadowRoot.getElementById("ch-cfg-title")?.value || "⏰ {section}",
        message_template: this.shadowRoot.getElementById("ch-cfg-message")?.value || "{message}",
        repeating: Boolean(this.shadowRoot.getElementById("ch-cfg-repeating")?.checked),
        repeat_count: Number(this.shadowRoot.getElementById("ch-cfg-repeat-count")?.value || 20),
        repeat_interval: Number(this.shadowRoot.getElementById("ch-cfg-repeat-interval")?.value || 5),
        stop_on_dismiss: Boolean(this.shadowRoot.getElementById("ch-cfg-stop-on-dismiss")?.checked),
        android_alarm_stream: Boolean(this.shadowRoot.getElementById("ch-cfg-android-stream")?.checked),
        persistent: Boolean(this.shadowRoot.getElementById("ch-cfg-persistent")?.checked),
        ios_critical: Boolean(this.shadowRoot.getElementById("ch-cfg-ios-critical")?.checked),
        include_snooze: Boolean(this.shadowRoot.getElementById("ch-cfg-snooze-btn")?.checked),
      };
    } else if (channel_type === "notify_entity") {
      const checked = Array.from(
        this.shadowRoot.querySelectorAll(".ch-notify-entity-cb:checked")
      ).map((cb) => cb.value.trim());
      const extras = (this.shadowRoot.getElementById("ch-cfg-extra-entities")?.value || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const entity_ids = Array.from(new Set([...checked, ...extras])).filter(
        (eid) => eid && eid !== "notify.everywhere_announce"
      );
      if (entity_ids.length === 0) {
        this._showToast("Select at least one notify entity", true);
        return;
      }
      config = {
        entity_ids,
        message_template: this.shadowRoot.getElementById("ch-cfg-message")?.value || "Alert: {name}",
        title_template: this.shadowRoot.getElementById("ch-cfg-title")?.value.trim() || "",
      };
    } else if (channel_type === "tts") {
      const tts_entity_id = this.shadowRoot.getElementById("ch-cfg-tts")?.value.trim();
      const media_player_entity_id = this.shadowRoot.getElementById("ch-cfg-player")?.value.trim();
      if (!tts_entity_id || !media_player_entity_id) {
        this._showToast("Both TTS entity and Media Player are required", true);
        return;
      }
      config = {
        tts_entity_id,
        media_player_entity_id,
        message_template: this.shadowRoot.getElementById("ch-cfg-message")?.value || "Alarm: {message}",
      };
    } else if (channel_type === "custom_action") {
      const service = this.shadowRoot.getElementById("ch-cfg-custom-service")?.value.trim();
      if (!service || !service.includes(".")) {
        this._showToast("Enter a valid domain.service action", true);
        return;
      }
      let parsedData = {};
      const rawJson = this.shadowRoot.getElementById("ch-cfg-custom-data")?.value.trim();
      if (rawJson) {
        try {
          parsedData = JSON.parse(rawJson);
        } catch (_err) {
          this._showToast("Service Data must be valid JSON", true);
          return;
        }
      }
      config = { service, data: parsedData };
    }

    if (this._modal?.channel) {
      await this._callWS(`${DOMAIN}/channel/update`, {
        channel_id: this._modal.channel.id,
        name,
        channel_type,
        icon,
        enabled,
        is_default,
        show_quick_toggle,
        config,
      });
      this._showToast("Channel updated");
    } else {
      await this._callWS(`${DOMAIN}/channel/create`, {
        name,
        channel_type,
        icon,
        enabled,
        is_default,
        show_quick_toggle,
        config,
      });
      this._showToast(`Created channel "${name}"`);
    }
    this._closeModal();
  }

  async _deleteChannelFromModal() {
    const ch = this._modal?.channel;
    if (!ch) return;
    if (!window.confirm(`Delete notification channel "${ch.name}"?`)) return;
    await this._callWS(`${DOMAIN}/channel/delete`, { channel_id: ch.id });
    this._showToast(`Deleted "${ch.name}"`);
    this._closeModal();
  }

  _openImportHelpersModal() {
    const sections = this._state?.sections || [];
    const helpers = this._targets?.input_datetimes || [];
    this._modal = { type: "import_helpers" };

    const root = this.shadowRoot.getElementById("modal-root");
    root.innerHTML = `
      <div class="modal-backdrop" data-action="close-modal">
        <div class="modal" role="dialog">
          <div class="modal-header">
            <h2>Import input_datetime Helpers</h2>
            <button class="icon-btn" data-action="close-modal">
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
          <div class="modal-body">
            ${
              sections.length === 0
                ? `<p class="help-text">Create a section first before importing helpers.</p>`
                : `
                  <div class="field">
                    <label>Target Section</label>
                    <select id="imp-section">
                      ${sections
                        .map((s) => `<option value="${escapeHtml(s.id)}">${escapeHtml(s.name)}</option>`)
                        .join("")}
                    </select>
                  </div>
                  <div class="field">
                    <label>Select Helpers to Import (${helpers.length} found)</label>
                    <div class="preview-box" style="max-height:260px">
                      ${
                        helpers.length === 0
                          ? `<div class="help-text">No input_datetime helpers found in Home Assistant.</div>`
                          : helpers
                              .map(
                                (h) => `
                              <label class="checkbox-row" style="padding:4px 0">
                                <input type="checkbox" class="imp-helper-cb" value="${escapeHtml(h.entity_id)}"
                                       ${h.has_matching_boolean ? "checked" : ""}>
                                <span>${escapeHtml(h.name)} <span class="help-text">(${escapeHtml(h.state)})</span></span>
                              </label>
                            `
                              )
                              .join("")
                      }
                    </div>
                  </div>
                `
            }
          </div>
          <div class="modal-footer">
            <button class="btn" data-action="close-modal">Cancel</button>
            ${
              sections.length > 0 && helpers.length > 0
                ? `<button class="btn primary" data-action="submit-import-helpers">Import Selected</button>`
                : ""
            }
          </div>
        </div>
      </div>
    `;
  }

  async _submitImportHelpersModal() {
    const section_id = this.shadowRoot.getElementById("imp-section")?.value;
    const entity_ids = Array.from(
      this.shadowRoot.querySelectorAll(".imp-helper-cb:checked")
    ).map((el) => el.value);
    if (!section_id || entity_ids.length === 0) {
      this._showToast("Select at least one helper to import", true);
      return;
    }
    const res = await this._callWS(`${DOMAIN}/import/input_datetimes`, {
      section_id,
      entity_ids,
    });
    this._showToast(`Imported ${res.imported_count} alarms!`);
    this._closeModal();
    this._activeTab = "alarms";
    this._renderContent();
  }

  async _submitSettings() {
    const time_format = this.shadowRoot.getElementById("set-time-format")?.value || "12h";
    const default_snooze_minutes = Number(
      this.shadowRoot.getElementById("set-snooze-mins")?.value || 5
    );
    const include_quick_timers_in_next_alarm = Boolean(
      this.shadowRoot.getElementById("set-include-qt")?.checked
    );
    const presetsRaw = this.shadowRoot.getElementById("set-presets")?.value || "";
    const quick_timer_presets = presetsRaw
      .split(",")
      .map((p) => Math.round(Number(p.trim()) * 60))
      .filter((n) => Number.isFinite(n) && n >= 5);

    await this._callWS(`${DOMAIN}/settings/update`, {
      time_format,
      default_snooze_minutes,
      include_quick_timers_in_next_alarm,
      ...(quick_timer_presets.length > 0 ? { quick_timer_presets } : {}),
    });
    this._showToast("Settings saved");
  }
}

if (!customElements.get("mc-timers-panel")) {
  customElements.define("mc-timers-panel", MCTimersPanel);
}
