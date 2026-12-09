"""Data coordinator for the Eurotherm Smart365 integration."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_MODULES,
    MAX_ZONES,
    MODULE_BLOCK_LEN,
    MODULE_NUM_SENSORS,
    REG_NUM_ZONES,
    REG_OUTDOOR_TEMP,
    REG_SERIAL_HIGH,
    ROOM_MANUAL_TEMP,
    ROOM_MODE,
    ROOM_MODE_MANUAL,
    SETBACK,
    ROOM_BLOCK_LEN,
    ROOM_SENSOR_TYPE,
    ROOM_ZONE_ID,
    ROOMS_PER_MODULE,
    ZONE_BLOCK_LEN,
    ZONE_ID,
    ZONE_MODULE_BITMAP,
    ZONE_OPERATIVE_MODE,
    from_temperature,
    module_address,
    room_address,
    to_temperature,
    zone_address,
)
from .modbus import Smart365Client, Smart365Error, Smart365ModbusException

_LOGGER = logging.getLogger(__name__)

type Smart365ConfigEntry = ConfigEntry[Smart365Coordinator]


@dataclass(frozen=True)
class Room:
    """A room discovered on the system."""

    module: int
    index: int
    zone: int
    sensor_type: int

    @property
    def key(self) -> str:
        """Stable identifier of the room."""
        return f"{self.module}_{self.index}"

    @property
    def number(self) -> int:
        """1-based room number across all modules."""
        return self.module * ROOMS_PER_MODULE + self.index + 1


@dataclass
class Topology:
    """Zones, modules and rooms present on the system."""

    zones: list[int] = field(default_factory=list)
    modules: list[int] = field(default_factory=list)
    rooms: list[Room] = field(default_factory=list)
    # Zones not found at the expected address: reported in Repairs
    bad_zones: list[int] = field(default_factory=list)


@dataclass
class Smart365Data:
    """A snapshot of all polled registers."""

    outdoor_temp_raw: int | None = None
    zones: dict[int, list[int]] = field(default_factory=dict)
    modules: dict[int, list[int]] = field(default_factory=dict)
    rooms: dict[str, list[int]] = field(default_factory=dict)


class Smart365Coordinator(DataUpdateCoordinator[Smart365Data]):
    """Polls the SmartComfort 365 over Modbus TCP."""

    config_entry: Smart365ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: Smart365ConfigEntry, client: Smart365Client
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.client = client
        self.topology = Topology()
        # Registry ids of the panel and zone devices, filled in by async_setup_entry
        self.device_ids: dict[str, str] = {}

    async def _async_setup(self) -> None:
        try:
            self.topology = await discover(self.client)
        except Smart365Error as err:
            raise UpdateFailed(f"Discovery failed: {err}") from err
        _LOGGER.debug("Discovered topology: %s", self.topology)
        issue_id = f"zone_address_{self.config_entry.entry_id}"
        if self.topology.bad_zones:
            ir.async_create_issue(
                self.hass, DOMAIN, issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="zone_address",
                translation_placeholders={
                    "zones": ", ".join(str(zone + 1) for zone in self.topology.bad_zones)
                },
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        # shortcut: unique_id uses registers 50-51, while Rev.06 suggests 51 (high) and 52 (low).
        # Logged to check on a real panel before changing it (that needs an entry migration).
        try:
            serial = await self.client.read_registers(REG_SERIAL_HIGH, 3)
            _LOGGER.debug("Serial registers 50-52: %s", serial)
        except Smart365Error as err:
            _LOGGER.debug("Serial registers 50-52 not readable: %s", err)

    async def _async_update_data(self) -> Smart365Data:
        client = self.client
        data = Smart365Data()
        try:
            data.outdoor_temp_raw = (await client.read_registers(REG_OUTDOOR_TEMP, 1))[0]
            for zone in self.topology.zones:
                await self._read_block(
                    data.zones, zone, zone_address(zone), ZONE_BLOCK_LEN
                )
            for module in self.topology.modules:
                await self._read_block(
                    data.modules, module, module_address(module), MODULE_BLOCK_LEN
                )
            for room in self.topology.rooms:
                await self._read_block(
                    data.rooms, room.key, room_address(room.module, room.index), ROOM_BLOCK_LEN
                )
        except Smart365Error as err:
            raise UpdateFailed(str(err)) from err
        await self._keep_off_rooms_off(data)
        return data

    async def _keep_off_rooms_off(self, data: Smart365Data) -> None:
        """Move rooms emulating OFF to the current season's OFF temperature.

        Otherwise, after a season change made anywhere (HA, panel, app), a room
        left at 5 °C would be cooled to 5 °C, or one at 35 °C heated to 35 °C.
        Checked on every poll, so a change made while HA was down is caught too.
        """
        for room in self.topology.rooms:
            zone_regs = data.zones.get(room.zone)
            room_regs = data.rooms.get(room.key)
            if zone_regs is None or room_regs is None or room_regs[ROOM_MODE] != ROOM_MODE_MANUAL:
                continue
            setback = SETBACK.get(zone_regs[ZONE_OPERATIVE_MODE])
            manual = to_temperature(room_regs[ROOM_MANUAL_TEMP])
            if setback is None or manual == setback or manual not in SETBACK.values():
                continue
            address = room_address(room.module, room.index, ROOM_MANUAL_TEMP)
            try:
                await self.client_write(address, from_temperature(setback))
            except HomeAssistantError as err:
                _LOGGER.warning("Room %s: cannot keep it off after the season change: %s",
                                room.number, err)

    async def _read_block(self, store: dict, key: object, address: int, count: int) -> None:
        """Read a block; a Modbus exception only makes that block unavailable."""
        try:
            store[key] = await self.client.read_registers(address, count)
        except Smart365ModbusException as err:
            _LOGGER.warning("Registers %s..%s not readable: %s", address, address + count - 1, err)

    async def client_write(self, address: int, value: int, verify: bool = True) -> None:
        """Write a register without refreshing, reading it back unless verify is False."""
        try:
            await self.client.write_register(address, value)
            actual = (await self.client.read_registers(address, 1))[0] if verify else value
        except Smart365Error as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        if actual != value:
            # e.g. zone off or air boost ignored, or a temperature clamped by the panel
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_rejected",
                translation_placeholders={
                    "address": str(address), "value": str(value), "actual": str(actual)
                },
            )

    async def async_write(self, address: int, value: int, verify: bool = True) -> None:
        """Write a register and refresh the data."""
        try:
            await self.client_write(address, value, verify)
        finally:
            await self.async_refresh()


async def discover(client: Smart365Client) -> Topology:
    """Find zones, modules and rooms configured on the system."""
    topology = Topology()
    num_zones = (await client.read_registers(REG_NUM_ZONES, 1))[0]
    topology.zones = list(range(min(max(num_zones, 1), MAX_ZONES)))

    modules: set[int] = set()
    for zone in topology.zones:
        try:
            zone_id = (await client.read_registers(zone_address(zone, ZONE_ID), 1))[0]
            bitmap = (await client.read_registers(zone_address(zone, ZONE_MODULE_BITMAP), 1))[0]
        except Smart365ModbusException as err:
            # Zones 4+ may sit elsewhere (see the Rev.06 note in const.py): keep the others.
            _LOGGER.warning("Zone %s: registers not readable, address formula may be wrong: %s",
                            zone, err)
            topology.bad_zones.append(zone)
            continue
        if zone_id != zone:
            topology.bad_zones.append(zone)
            _LOGGER.warning(
                "Zone %s: register %s holds Zone ID %s, the address formula may be wrong",
                zone, zone_address(zone, ZONE_ID), zone_id,
            )
        modules.update(m for m in range(MAX_MODULES) if bitmap & (1 << m))
    if not modules:
        modules = {0}
    topology.modules = sorted(modules)

    for module in topology.modules:
        try:
            info = await client.read_registers(module_address(module), MODULE_BLOCK_LEN)
            num_sensors = info[MODULE_NUM_SENSORS]
        except Smart365ModbusException as err:
            _LOGGER.warning("Module %s: registers not readable: %s", module, err)
            num_sensors = 0  # rooms are still found by their sensor type
        readable: dict[int, list[int]] = {}
        for index in range(ROOMS_PER_MODULE):
            try:
                readable[index] = await client.read_registers(
                    room_address(module, index), ROOM_BLOCK_LEN
                )
            except Smart365ModbusException:
                continue
        found = [
            Room(module, index, regs[ROOM_ZONE_ID], regs[ROOM_SENSOR_TYPE])
            for index, regs in readable.items()
            if regs[ROOM_SENSOR_TYPE] != 0
        ]
        if not found:
            # Fall back on the sensor count when sensor types are not reported.
            found = [
                Room(module, index, regs[ROOM_ZONE_ID], regs[ROOM_SENSOR_TYPE])
                for index, regs in readable.items()
                if index < num_sensors
            ]
        topology.rooms.extend(found)
    return topology
