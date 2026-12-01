"""Config flow and options flow for MC Timers & Alarms."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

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
    INTEGRATION_NAME,
)


def _build_schema(defaults: dict[str, Any]) -> vol.Schema:
    """Build shared voluptuous schema for config and options flows."""
    return vol.Schema(
        {
            vol.Required(
                CONF_SIDEBAR_TITLE,
                default=defaults.get(CONF_SIDEBAR_TITLE, DEFAULT_SIDEBAR_TITLE),
            ): selector.TextSelector(),
            vol.Required(
                CONF_SIDEBAR_ICON,
                default=defaults.get(CONF_SIDEBAR_ICON, DEFAULT_SIDEBAR_ICON),
            ): selector.IconSelector(),
            vol.Required(
                CONF_REQUIRE_ADMIN,
                default=defaults.get(CONF_REQUIRE_ADMIN, DEFAULT_REQUIRE_ADMIN),
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_DEFAULT_SNOOZE_MINUTES,
                default=defaults.get(
                    CONF_DEFAULT_SNOOZE_MINUTES, DEFAULT_SNOOZE_MINUTES
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    max=60,
                    step=1,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_TIME_FORMAT,
                default=defaults.get(CONF_TIME_FORMAT, DEFAULT_TIME_FORMAT),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(value="12h", label="12-hour (1:30 PM)"),
                        selector.SelectOptionDict(value="24h", label="24-hour (13:30)"),
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )


class MCTimersConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for MC Timers & Alarms."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        if user_input is not None:
            data = {
                CONF_SIDEBAR_TITLE: str(user_input[CONF_SIDEBAR_TITLE]).strip()
                or DEFAULT_SIDEBAR_TITLE,
                CONF_SIDEBAR_ICON: str(user_input[CONF_SIDEBAR_ICON]).strip()
                or DEFAULT_SIDEBAR_ICON,
                CONF_REQUIRE_ADMIN: bool(user_input[CONF_REQUIRE_ADMIN]),
                CONF_DEFAULT_SNOOZE_MINUTES: int(user_input[CONF_DEFAULT_SNOOZE_MINUTES]),
                CONF_TIME_FORMAT: str(user_input[CONF_TIME_FORMAT]),
            }
            return self.async_create_entry(title=INTEGRATION_NAME, data=data)

        return self.async_show_form(
            step_id="user",
            data_schema=_build_schema({}),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> MCTimersOptionsFlow:
        """Return the options flow handler."""
        return MCTimersOptionsFlow()


class MCTimersOptionsFlow(OptionsFlow):
    """Handle options flow for MC Timers & Alarms."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage integration options."""
        if user_input is not None:
            data = {
                CONF_SIDEBAR_TITLE: str(user_input[CONF_SIDEBAR_TITLE]).strip()
                or DEFAULT_SIDEBAR_TITLE,
                CONF_SIDEBAR_ICON: str(user_input[CONF_SIDEBAR_ICON]).strip()
                or DEFAULT_SIDEBAR_ICON,
                CONF_REQUIRE_ADMIN: bool(user_input[CONF_REQUIRE_ADMIN]),
                CONF_DEFAULT_SNOOZE_MINUTES: int(user_input[CONF_DEFAULT_SNOOZE_MINUTES]),
                CONF_TIME_FORMAT: str(user_input[CONF_TIME_FORMAT]),
            }
            return self.async_create_entry(title="", data=data)

        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=_build_schema(current),
        )
