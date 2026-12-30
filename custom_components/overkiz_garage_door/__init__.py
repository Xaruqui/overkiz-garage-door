"""Keep an Overkiz (Somfy) garage door in sync with its motor."""

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ConfigEntryNotReady, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_NAMES,
    CONF_DEVICE_URL,
    CONF_INTERVAL_CLOSED,
    CONF_INTERVAL_OPEN,
    DEFAULT_INTERVAL_CLOSED,
    DEFAULT_INTERVAL_OPEN,
    DOMAIN,
    SERVICE_READ_MOTOR_DATA,
)
from .door import GarageDoor, supported_doors

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.BUTTON, Platform.COVER]

type GarageDoorConfigEntry = ConfigEntry[GarageDoor]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the service."""

    async def read_motor_data(call: ServiceCall) -> ServiceResponse:
        entry = hass.config_entries.async_get_entry(call.data["config_entry_id"])
        if (
            entry is None
            or entry.domain != DOMAIN
            or entry.state is not ConfigEntryState.LOADED
        ):
            raise ServiceValidationError("The garage door is not loaded")
        return await entry.runtime_data.async_read_motor_data(call.data[ATTR_NAMES])

    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_READ_MOTOR_DATA,
        read_motor_data,
        vol.Schema(
            {
                vol.Required("config_entry_id"): cv.string,
                vol.Required(ATTR_NAMES): vol.All(cv.ensure_list, [cv.string]),
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: GarageDoorConfigEntry) -> bool:
    """Set up a garage door."""
    url = entry.data[CONF_DEVICE_URL]
    if (found := supported_doors(hass).get(url)) is None:
        raise ConfigEntryNotReady("Overkiz has not loaded this garage door yet")
    overkiz_entry, _ = found

    door = GarageDoor(
        hass,
        overkiz_entry,
        url,
        int(entry.options.get(CONF_INTERVAL_OPEN, DEFAULT_INTERVAL_OPEN)),
        int(entry.options.get(CONF_INTERVAL_CLOSED, DEFAULT_INTERVAL_CLOSED)),
    )
    entry.runtime_data = door
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(door.async_start())

    @callback
    def overkiz_changed() -> None:
        """Follow the new coordinator after Overkiz is reloaded."""
        if overkiz_entry.state is ConfigEntryState.LOADED:
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(overkiz_entry.async_on_state_change(overkiz_changed))
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(
    hass: HomeAssistant, entry: GarageDoorConfigEntry
) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: GarageDoorConfigEntry) -> bool:
    """Unload a garage door."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
