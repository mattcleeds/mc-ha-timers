"""The MC Timers & Alarms integration."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_DEFAULT_SNOOZE_MINUTES,
    CONF_REQUIRE_ADMIN,
    CONF_SIDEBAR_ICON,
    CONF_SIDEBAR_TITLE,
    CONF_TIME_FORMAT,
    DEFAULT_REQUIRE_ADMIN,
    DEFAULT_SIDEBAR_ICON,
    DEFAULT_SIDEBAR_TITLE,
    DEFAULT_SNOOZE_MINUTES,
    DEFAULT_TIME_FORMAT,
    DOMAIN,
    FRONTEND_PANEL_FILENAME,
    FRONTEND_STATIC_URL,
    FRONTEND_URL_PATH,
    FRONTEND_WEBCOMPONENT_NAME,
    PLATFORMS,
)
from .engine import TimersEngine
from .services import async_register_services, async_unregister_services
from .storage import TimersStorage
from .websocket_api import async_register_websocket_commands

_LOGGER = logging.getLogger(__name__)

PANEL_VERSION = "1.0.2"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up integration-level WebSocket API and static panel assets once."""
    domain_data = hass.data.setdefault(DOMAIN, {})

    if not domain_data.get("ws_registered"):
        async_register_websocket_commands(hass)
        domain_data["ws_registered"] = True

    if not domain_data.get("static_registered"):
        panel_file = Path(__file__).parent / "frontend" / FRONTEND_PANEL_FILENAME
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    f"{FRONTEND_STATIC_URL}/{FRONTEND_PANEL_FILENAME}",
                    str(panel_file),
                    cache_headers=False,
                )
            ]
        )
        domain_data["static_registered"] = True

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up MC Timers & Alarms from a config entry."""
    domain_data = hass.data.setdefault(DOMAIN, {})

    storage = TimersStorage(hass)
    await storage.async_load()

    # Seed defaults into storage on first setup (in-panel changes remain persisted afterwards)
    merged = {**entry.data, **entry.options}
    if storage.is_new:
        await storage.async_update_settings(
            time_format=merged.get(CONF_TIME_FORMAT, DEFAULT_TIME_FORMAT),
            default_snooze_minutes=int(
                merged.get(CONF_DEFAULT_SNOOZE_MINUTES, DEFAULT_SNOOZE_MINUTES)
            ),
        )

    engine = TimersEngine(hass, storage)
    await engine.async_start()

    entry.runtime_data = engine
    domain_data["engine"] = engine

    await async_register_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    sidebar_title = merged.get(CONF_SIDEBAR_TITLE, DEFAULT_SIDEBAR_TITLE)
    sidebar_icon = merged.get(CONF_SIDEBAR_ICON, DEFAULT_SIDEBAR_ICON)
    require_admin = bool(merged.get(CONF_REQUIRE_ADMIN, DEFAULT_REQUIRE_ADMIN))

    await panel_custom.async_register_panel(
        hass=hass,
        frontend_url_path=FRONTEND_URL_PATH,
        webcomponent_name=FRONTEND_WEBCOMPONENT_NAME,
        sidebar_title=sidebar_title,
        sidebar_icon=sidebar_icon,
        module_url=f"{FRONTEND_STATIC_URL}/{FRONTEND_PANEL_FILENAME}?v={PANEL_VERSION}",
        require_admin=require_admin,
        config={"domain": DOMAIN, "version": PANEL_VERSION},
    )

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    _LOGGER.info("MC Timers & Alarms ready (sidebar: %s)", sidebar_title)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Apply updated options and reload integration."""
    engine: TimersEngine | None = getattr(entry, "runtime_data", None)
    if engine is not None and entry.options:
        await engine.storage.async_update_settings(
            time_format=entry.options.get(
                CONF_TIME_FORMAT, engine.storage.time_format
            ),
            default_snooze_minutes=int(
                entry.options.get(
                    CONF_DEFAULT_SNOOZE_MINUTES,
                    engine.storage.resolve_snooze_minutes(),
                )
            ),
        )
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload MC Timers & Alarms config entry."""
    frontend.async_remove_panel(hass, FRONTEND_URL_PATH)

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    engine: TimersEngine | None = getattr(entry, "runtime_data", None)
    if engine is not None:
        await engine.async_stop()

    domain_data = hass.data.get(DOMAIN)
    if isinstance(domain_data, dict):
        domain_data.pop("engine", None)

    await async_unregister_services(hass)
    return unload_ok
