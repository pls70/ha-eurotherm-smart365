"""Binary sensors for the Eurotherm Smart365 integration."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    ERR_BATTERY,
    ERR_CONDENSATION,
    ERR_HIGH_HUMIDITY,
    ERR_SENSOR_FAULT,
    MODULE_COMM_ERRORS,
    ROOM_SENSOR_ERRORS,
    SENSOR_TYPE_TEMP_HUMIDITY,
)
from .coordinator import Room, Smart365ConfigEntry, Smart365Coordinator
from .entity import Smart365Entity, Smart365RoomEntity


@dataclass(frozen=True, kw_only=True)
class RoomErrorDescription(BinarySensorEntityDescription):
    """Describes a binary sensor built from the room error bit mask."""

    mask: int
    needs_humidity: bool = False


ROOM_ERRORS = (
    RoomErrorDescription(
        key="battery",
        device_class=BinarySensorDeviceClass.BATTERY,
        entity_category=EntityCategory.DIAGNOSTIC,
        mask=ERR_BATTERY,
    ),
    RoomErrorDescription(
        key="sensor_fault",
        translation_key="sensor_fault",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        mask=ERR_SENSOR_FAULT,
    ),
    RoomErrorDescription(
        key="condensation",
        translation_key="condensation",
        device_class=BinarySensorDeviceClass.MOISTURE,
        mask=ERR_CONDENSATION,
        needs_humidity=True,
    ),
    RoomErrorDescription(
        key="high_humidity",
        translation_key="high_humidity",
        mask=ERR_HIGH_HUMIDITY,
        needs_humidity=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Smart365ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensors."""
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [
        ModuleCommErrorSensor(coordinator, module) for module in coordinator.topology.modules
    ]
    entities.extend(
        RoomErrorSensor(coordinator, room, description)
        for room in coordinator.topology.rooms
        for description in ROOM_ERRORS
        if room.sensor_type == SENSOR_TYPE_TEMP_HUMIDITY or not description.needs_humidity
    )
    async_add_entities(entities)


class RoomErrorSensor(Smart365RoomEntity, BinarySensorEntity):
    """A flag from the room sensor error mask."""

    entity_description: RoomErrorDescription

    def __init__(
        self, coordinator: Smart365Coordinator, room: Room, description: RoomErrorDescription
    ) -> None:
        super().__init__(coordinator, room, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool:
        return bool(self.room_regs[ROOM_SENSOR_ERRORS] & self.entity_description.mask)


class ModuleCommErrorSensor(Smart365Entity, BinarySensorEntity):
    """On when a module (base) lost contact with one of its room sensors."""

    _attr_translation_key = "sensor_comm_error"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: Smart365Coordinator, module: int) -> None:
        super().__init__(coordinator, f"module{module}_comm_error")
        self._module = module
        self._attr_translation_placeholders = {"module": str(module + 1)}

    @property
    def _mask(self) -> int | None:
        regs = self.coordinator.data.modules.get(self._module)
        return None if regs is None else regs[MODULE_COMM_ERRORS]

    @property
    def available(self) -> bool:
        return super().available and self._mask is not None

    @property
    def is_on(self) -> bool:
        return bool(self._mask)

    @property
    def extra_state_attributes(self) -> dict[str, list[int]]:
        mask = self._mask or 0
        return {"failed_sensors": [i + 1 for i in range(8) if mask & (1 << i)]}
