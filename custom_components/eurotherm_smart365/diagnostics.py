"""Diagnostics for the Eurotherm Smart365 integration."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import DUMP_BLOCKS
from .coordinator import Smart365ConfigEntry
from .modbus import Smart365Error, Smart365ModbusException


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: Smart365ConfigEntry
) -> dict[str, Any]:
    """Return the discovered topology and a raw dump of the panel registers.

    "registers" has the format of tests/fixtures/real_panel.json: save it there
    to run the tests on a real panel's data.
    """
    coordinator = entry.runtime_data
    registers: dict[str, int] = {}
    error = None
    for address, count in DUMP_BLOCKS:
        try:
            values = await coordinator.client.read_registers(address, count)
        except Smart365ModbusException:
            continue  # block not present on this panel
        except Smart365Error as err:
            error = f"stopped at register {address}: {err}"  # panel unreachable: do not wait on every block
            break
        registers.update((str(a), v) for a, v in zip(range(address, address + count), values))
    return {
        "entry": async_redact_data(dict(entry.data), {CONF_HOST}),
        "topology": asdict(coordinator.topology),
        "registers": registers,
        "error": error,
    }
