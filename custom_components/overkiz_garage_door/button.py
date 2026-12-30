"""Button to ask the motor for its state now."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GarageDoorConfigEntry
from .entity import GarageDoorEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GarageDoorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the button."""
    async_add_entities([RefreshButton(entry.runtime_data, "refresh")])


class RefreshButton(GarageDoorEntity, ButtonEntity):
    """Ask the motor for its real state."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_press(self) -> None:
        """Handle the press."""
        await self.door.async_refresh()
