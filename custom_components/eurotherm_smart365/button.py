"""Rediscovery button for the Eurotherm Smart365 integration."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import Smart365ConfigEntry, Smart365Coordinator
from .entity import Smart365Entity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Smart365ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the rediscovery button."""
    async_add_entities([RediscoverButton(entry.runtime_data)])


class RediscoverButton(Smart365Entity, ButtonEntity):
    """Reload the integration to find zones, modules and rooms again."""

    _attr_translation_key = "rediscover"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Smart365Coordinator) -> None:
        super().__init__(coordinator, "rediscover")

    async def async_press(self) -> None:
        self.hass.config_entries.async_schedule_reload(self.coordinator.config_entry.entry_id)
