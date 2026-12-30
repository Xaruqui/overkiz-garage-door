"""Config flow."""

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
)

from .const import (
    CONF_CLOSE_TIME,
    CONF_DEVICE_URL,
    CONF_INTERVAL_CLOSED,
    CONF_INTERVAL_OPEN,
    CONF_OPEN_TIME,
    DEFAULT_INTERVAL_CLOSED,
    DEFAULT_INTERVAL_OPEN,
    DOMAIN,
)
from .door import supported_doors


def _seconds(minimum: float, maximum: float, step: float = 1) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            unit_of_measurement="s",
            mode=NumberSelectorMode.BOX,
        )
    )


class GarageDoorConfigFlow(ConfigFlow, domain=DOMAIN):
    """Pick one of the doors of the Overkiz integration."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the door."""
        configured = self._async_current_ids()
        doors = {
            url: device.label
            for url, (_, device) in supported_doors(self.hass).items()
            if url not in configured
        }
        if not doors:
            return self.async_abort(reason="no_doors")
        if user_input is not None:
            url = user_input[CONF_DEVICE_URL]
            await self.async_set_unique_id(url)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=doors[url], data=user_input)
        return self.async_show_form(
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE_URL, default=next(iter(doors))): (
                        SelectSelector(
                            SelectSelectorConfig(
                                options=[
                                    SelectOptionDict(value=url, label=label)
                                    for url, label in doors.items()
                                ]
                            )
                        )
                    )
                }
            )
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return GarageDoorOptionsFlow()


class GarageDoorOptionsFlow(OptionsFlow):
    """Change intervals and travel times."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options."""
        errors = {}
        if user_input is not None:
            if bool(user_input.get(CONF_OPEN_TIME)) != bool(
                user_input.get(CONF_CLOSE_TIME)
            ):
                errors["base"] = "both_times"
            else:
                return self.async_create_entry(data=user_input)
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_INTERVAL_OPEN, default=DEFAULT_INTERVAL_OPEN
                ): _seconds(15, 3600),
                vol.Required(
                    CONF_INTERVAL_CLOSED, default=DEFAULT_INTERVAL_CLOSED
                ): _seconds(60, 3600),
                vol.Optional(CONF_OPEN_TIME): _seconds(0, 120, 0.1),
                vol.Optional(CONF_CLOSE_TIME): _seconds(0, 120, 0.1),
            }
        )
        return self.async_show_form(
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or self.config_entry.options
            ),
            errors=errors,
        )
