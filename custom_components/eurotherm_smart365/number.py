"""Outdoor temperature override for the Eurotherm Smart365 integration."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import REG_OUTDOOR_TEMP, from_temperature, to_temperature
from .coordinator import Smart365ConfigEntry, Smart365Coordinator
from .entity import Smart365Entity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Smart365ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the outdoor temperature input."""
    async_add_entities([OutdoorTemperatureInput(entry.runtime_data)])


class OutdoorTemperatureInput(Smart365Entity, NumberEntity):
    """Feed the panel an outdoor temperature (register 58).

    Per the manual each write is valid for 1 hour, after which the panel falls
    back to its default: repeat the write from an automation at least hourly.
    """

    _attr_translation_key = "outdoor_temperature_input"
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = -50
    _attr_native_max_value = 60
    _attr_native_step = 0.1
    _attr_mode = NumberMode.BOX
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: Smart365Coordinator) -> None:
        super().__init__(coordinator, "outdoor_temperature_input")

    @property
    def native_value(self) -> float | None:
        raw = self.coordinator.data.outdoor_temp_raw
        return None if raw is None else to_temperature(raw)

    async def async_set_native_value(self, value: float) -> None:
        # Register 58 reads back the temperature in use, not the one written: no check.
        await self.coordinator.async_write(
            REG_OUTDOOR_TEMP, from_temperature(value), verify=False
        )
