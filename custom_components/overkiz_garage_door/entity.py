"""Base entity."""

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import Entity

from .const import OVERKIZ_DOMAIN
from .door import GarageDoor


class GarageDoorEntity(Entity):
    """Entity shown on the device of the Overkiz integration."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, door: GarageDoor, key: str) -> None:
        """Initialize the entity."""
        self.door = door
        self._attr_translation_key = key
        self._attr_unique_id = f"{door.device_url}-{key}"
        self.device_entry = dr.async_get(door.hass).async_get_device_by_identifier(
            (OVERKIZ_DOMAIN, door.device_url), door.overkiz_entry.entry_id
        )

    @property
    def available(self) -> bool:
        """Return if Overkiz can reach the door."""
        coordinator = self.door.coordinator
        return (
            coordinator is not None
            and coordinator.last_update_success
            and self.door.device is not None
            and self.door.device.identifier.gateway_id
            not in coordinator.unreachable_gateways
        )

    async def async_added_to_hass(self) -> None:
        """Follow the Overkiz coordinator."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.door.coordinator.async_add_listener(self._async_door_updated)
        )

    def _async_door_updated(self) -> None:
        self.async_write_ha_state()
