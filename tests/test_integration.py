"""Tests for the Eurotherm Smart365 integration."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.components.climate import HVACMode
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from pytest_homeassistant.common import MockConfigEntry

from custom_components.eurotherm_smart365.const import CONF_UNIT_ID, DOMAIN
from custom_components.eurotherm_smart365.modbus import Smart365Client

import json
from pathlib import Path

import pytest

from .fake_device import FakeSmart365


def entry_data(device: FakeSmart365) -> dict:
    return {CONF_HOST: "127.0.0.1", CONF_PORT: device.port, CONF_UNIT_ID: 1}


async def setup(hass: HomeAssistant, device: FakeSmart365) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=entry_data(device), unique_id="65538")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_config_flow(hass: HomeAssistant, device: FakeSmart365) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], entry_data(device))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == str((1 << 16) | 2)


async def test_config_flow_cannot_connect(hass: HomeAssistant, device: FakeSmart365) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    data = entry_data(device) | {CONF_PORT: 1}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_setup_discovers_rooms(hass: HomeAssistant, device: FakeSmart365) -> None:
    await setup(hass, device)
    climates = hass.states.async_entity_ids("climate")
    assert len(climates) == 6
    state = hass.states.get("climate.stanza_1")
    assert state.state == HVACMode.AUTO
    assert state.attributes["current_temperature"] == 19.0
    assert state.attributes["temperature"] == 20.0
    assert hass.states.get("sensor.smartcomfort_365_outdoor_temperature").state == "12.0"
    assert hass.states.get("select.zona_1_mode").state == "home"
    # Temperature-only sensors: no humidity entities
    assert not [s for s in hass.states.async_entity_ids("sensor") if "humidity" in s]
    registry = er.async_get(hass)
    assert registry.async_get("switch.zona_1_air_renewal_boost").disabled
    assert not [key for key in ir.async_get(hass).issues if key[0] == DOMAIN]  # zone 1 answers


async def test_set_temperature(hass: HomeAssistant, device: FakeSmart365) -> None:
    await setup(hass, device)
    await hass.services.async_call(
        "climate", "set_temperature",
        {"entity_id": "climate.stanza_2", "temperature": 21.5}, blocking=True,
    )
    assert device.writes == [(1610, 215), (1609, 2)]
    await hass.async_block_till_done()
    assert hass.states.get("climate.stanza_2").state == HVACMode.HEAT

    device.writes.clear()
    await hass.services.async_call(
        "climate", "set_hvac_mode",
        {"entity_id": "climate.stanza_2", "hvac_mode": "auto"}, blocking=True,
    )
    assert device.writes == [(1609, 1)]


async def test_zone_off_and_season(hass: HomeAssistant, device: FakeSmart365) -> None:
    await setup(hass, device)
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.zona_1_mode", "option": "off"}, blocking=True,
    )
    assert device.writes == [(102, 1)]
    await hass.async_block_till_done()
    assert hass.states.get("climate.stanza_1").state == HVACMode.OFF

    device.registers[101] = 0
    await hass.config_entries.async_reload(
        hass.config_entries.async_entries(DOMAIN)[0].entry_id
    )
    await hass.async_block_till_done()
    device.registers[102] = 0
    await hass.config_entries.async_entries(DOMAIN)[0].runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("climate.stanza_1").attributes["hvac_modes"] == ["auto", "cool", "off"]


async def test_negative_outdoor_temperature(hass: HomeAssistant, device: FakeSmart365) -> None:
    device.registers[58] = 65536 - 35
    await setup(hass, device)
    outdoor = [s for s in hass.states.async_all("sensor") if "outdoor" in s.entity_id]
    assert outdoor and float(outdoor[0].state) == -3.5


def flow_sensors(hass: HomeAssistant, key: str) -> list[str]:
    registry = er.async_get(hass)
    return [e.entity_id for e in registry.entities.values() if e.unique_id.endswith(key)]


async def test_flow_probe_present(hass: HomeAssistant, device: FakeSmart365) -> None:
    await setup(hass, device)
    assert flow_sensors(hass, "module0_flow_temperature")
    assert flow_sensors(hass, "module0_flow_setpoint")


async def test_no_flow_probe(hass: HomeAssistant, device: FakeSmart365) -> None:
    device.registers[1146] = 0
    await setup(hass, device)
    assert not flow_sensors(hass, "module0_flow_temperature")
    assert flow_sensors(hass, "module0_flow_setpoint")


async def test_pseudo_off_and_back(hass: HomeAssistant, device: FakeSmart365) -> None:
    await setup(hass, device)
    await hass.services.async_call(
        "climate", "set_hvac_mode",
        {"entity_id": "climate.stanza_1", "hvac_mode": "off"}, blocking=True,
    )
    # Heating season: manual mode at the minimum temperature (5 °C)
    assert device.writes == [(1210, 50), (1209, 2)]
    device.registers[1208] = 50  # in manual mode the panel targets the setback temperature
    await hass.config_entries.async_entries(DOMAIN)[0].runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("climate.stanza_1").state == HVACMode.OFF

    device.writes.clear()
    await hass.services.async_call(
        "climate", "set_hvac_mode",
        {"entity_id": "climate.stanza_1", "hvac_mode": "heat"}, blocking=True,
    )
    # No manual setpoint remembered yet: falls back to 20 °C
    assert device.writes == [(1210, 200), (1209, 2)]


async def test_ignored_write_raises(hass: HomeAssistant, device: FakeSmart365) -> None:
    device.ignore_writes.add(102)
    await setup(hass, device)
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "select", "select_option",
            {"entity_id": "select.zona_1_mode", "option": "off"}, blocking=True,
        )
    assert err.value.translation_key == "write_rejected"


async def test_unreadable_room_only_loses_that_room(
    hass: HomeAssistant, device: FakeSmart365
) -> None:
    entry = await setup(hass, device)
    for address in range(1200 + 400 * 3, 1200 + 400 * 3 + 11):
        del device.registers[address]
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("climate.stanza_4").state == "unavailable"
    assert hass.states.get("climate.stanza_1").state == HVACMode.AUTO


async def test_module_comm_errors(hass: HomeAssistant, device: FakeSmart365) -> None:
    device.registers[1143] = 0b101
    await setup(hass, device)
    (entity_id,) = flow_sensors(hass, "module0_comm_error")
    state = hass.states.get(entity_id)
    assert state.state == "on"
    assert state.attributes["failed_sensors"] == [1, 3]


async def test_outdoor_input_and_rediscover(hass: HomeAssistant, device: FakeSmart365) -> None:
    entry = await setup(hass, device)
    registry = er.async_get(hass)
    (number_id,) = flow_sensors(hass, "outdoor_temperature_input")
    assert registry.async_get(number_id).disabled
    (button_id,) = flow_sensors(hass, "rediscover")
    device.registers[1200 + 400 * 6 + 3] = 1  # a seventh room appears
    await hass.services.async_call("button", "press", {"entity_id": button_id}, blocking=True)
    await hass.async_block_till_done()
    assert len(hass.states.async_entity_ids("climate")) == 7
    assert hass.config_entries.async_get_entry(entry.entry_id).state.name == "LOADED"


async def test_season_change_keeps_off_rooms_off(hass: HomeAssistant, device: FakeSmart365) -> None:
    entry = await setup(hass, device)
    await hass.services.async_call(
        "climate", "set_hvac_mode",
        {"entity_id": "climate.stanza_1", "hvac_mode": "off"}, blocking=True,
    )
    device.registers[1208] = 50  # the panel follows the manual temperature
    await entry.runtime_data.async_refresh()
    device.writes.clear()
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.zona_1_season", "option": "cooling"}, blocking=True,
    )
    # Cooling: the OFF temperature becomes 35 °C, not a 5 °C cooling target
    assert device.writes == [(101, 0), (1210, 350)]


async def test_season_changed_on_panel_keeps_off_rooms_off(
    hass: HomeAssistant, device: FakeSmart365
) -> None:
    entry = await setup(hass, device)
    device.registers[1209] = 2  # stanza 1 left in manual at 5 °C (emulated OFF)
    device.registers[1208] = device.registers[1210] = 50
    await entry.runtime_data.async_refresh()
    device.writes.clear()
    device.registers[101] = 0  # the season is switched from the panel, not from HA
    await entry.runtime_data.async_refresh()
    assert device.writes == [(1210, 350)]


async def test_set_temperature_with_off_turns_off(hass: HomeAssistant, device: FakeSmart365) -> None:
    await setup(hass, device)
    await hass.services.async_call(
        "climate", "set_temperature",
        {"entity_id": "climate.stanza_1", "temperature": 18, "hvac_mode": "off"}, blocking=True,
    )
    assert device.writes == [(1210, 50), (1209, 2)]


async def test_malformed_frame_reconnects(device: FakeSmart365) -> None:
    client = Smart365Client("127.0.0.1", device.port, 1)
    try:
        assert await client.read_registers(58, 1) == [120]
        device.malformed_next = True
        # The broken answer closes the connection; the retry on a new one succeeds.
        assert await client.read_registers(58, 1) == [120]
        assert await client.read_registers(59, 1) == [1]
    finally:
        await client.close()


async def test_high_humidity_blocks_cooling(hass: HomeAssistant, device: FakeSmart365) -> None:
    device.registers[1203] = 2  # room 1 measures humidity, the others do not
    device.registers[1204] = 16  # high humidity, cooling inhibited
    await setup(hass, device)
    (entity_id,) = flow_sensors(hass, "high_humidity")
    assert entity_id == flow_sensors(hass, "room0_0_high_humidity")[0]
    assert hass.states.get(entity_id).state == "on"
    (condensation,) = flow_sensors(hass, "condensation")
    assert hass.states.get(condensation).state == "off"


async def test_room_mode_sensor(hass: HomeAssistant, device: FakeSmart365) -> None:
    device.registers[1209] = 4  # room 1 in party mode, set from the panel
    device.registers[1209 + 400] = 9  # not in the manual
    await setup(hass, device)
    (party,) = flow_sensors(hass, "room0_0_room_mode")
    (unknown,) = flow_sensors(hass, "room0_1_room_mode")
    (auto,) = flow_sensors(hass, "room0_2_room_mode")
    assert hass.states.get(party).state == "party"
    assert hass.states.get(unknown).state == "unknown"
    assert hass.states.get(auto).state == "auto"
    # The climate entity shows party as its own mode, which is manual-like: not auto
    assert hass.states.get("climate.stanza_1").attributes["room_mode"] == "party"


async def test_module_type(hass: HomeAssistant, device: FakeSmart365) -> None:
    await setup(hass, device)
    (entity_id,) = flow_sensors(hass, "module0_type")
    assert hass.states.get(entity_id).state == "mix"
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    device.registers[1144] = 1
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "no_mix"


REAL_PANEL = Path(__file__).parent / "fixtures" / "real_panel.json"


@pytest.mark.skipif(not REAL_PANEL.exists(), reason="no dump: save the diagnostics 'registers' here")
async def test_real_panel_dump(hass: HomeAssistant, socket_enabled) -> None:
    """Addresses checked against a real panel, not against our reading of the manual."""
    registers = {int(a): v for a, v in json.loads(REAL_PANEL.read_text()).items()}
    device = FakeSmart365(registers)
    await device.start()
    try:
        await setup(hass, device)
        rooms = [
            (module, room)
            for module in range(8)
            for room in range(8)
            if registers.get(1203 + 400 * room + 3260 * module, 0) != 0  # sensor type
        ]
        assert len(hass.states.async_entity_ids("climate")) == len(rooms)
        assert not [
            s.entity_id for s in hass.states.async_all() if s.state == "unavailable"
        ]
    finally:
        await device.stop()


async def test_season_changed_while_ha_was_down(hass: HomeAssistant, device: FakeSmart365) -> None:
    device.registers[101] = 0  # already cooling when HA starts
    device.registers[1209] = 2  # stanza 1 still in manual at the heating OFF temperature
    device.registers[1208] = device.registers[1210] = 50
    await setup(hass, device)
    assert device.writes == [(1210, 350)]


async def test_zone_count_is_capped(hass: HomeAssistant, device: FakeSmart365) -> None:
    device.registers[59] = 500  # garbage: Rev.06 has at most 8 zones
    for zone in range(1, 8):
        base = 100 + 130 * zone
        device.registers.update({base: zone, base + 1: 1, base + 2: 0, base + 3: 0,
                                 base + 4: 1, base + 5: 0})
    await setup(hass, device)
    assert len([e for e in hass.states.async_entity_ids("select") if e.endswith("_mode")]) == 8


async def test_fallback_skips_unreadable_room(hass: HomeAssistant, device: FakeSmart365) -> None:
    for room in range(6):
        device.registers[1203 + 400 * room] = 0  # sensor types not reported
    for address in range(1200 + 400 * 3, 1200 + 400 * 3 + 11):
        del device.registers[address]
    await setup(hass, device)
    assert len(hass.states.async_entity_ids("climate")) == 5


async def test_remove_only_stale_devices(hass: HomeAssistant, device: FakeSmart365) -> None:
    from custom_components.eurotherm_smart365 import async_remove_config_entry_device

    entry = await setup(hass, device)
    registry = dr.async_get(hass)
    live, stale = (
        registry.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, key)})
        for key in ("65538_room0_0", "65538_room0_7")
    )
    assert not await async_remove_config_entry_device(hass, entry, live)
    assert await async_remove_config_entry_device(hass, entry, stale)


async def test_stale_response_is_discarded(device: FakeSmart365) -> None:
    client = Smart365Client("127.0.0.1", device.port, 1)
    try:
        device.stale_next = True
        # The late answer (999) to an older request must not be taken for this one.
        assert await client.read_registers(58, 1) == [120]
    finally:
        await client.close()


async def test_write_error_raises(hass: HomeAssistant, device: FakeSmart365) -> None:
    await setup(hass, device)
    del device.registers[1210]  # the panel answers this write with a Modbus exception
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "climate", "set_temperature",
            {"entity_id": "climate.stanza_1", "temperature": 21}, blocking=True,
        )
    assert err.value.translation_key == "write_failed"


async def test_unreadable_zone_and_module_do_not_stop_setup(
    hass: HomeAssistant, device: FakeSmart365
) -> None:
    device.registers[59] = 2  # zone 2 (registers 230..235) does not answer
    for address in range(1140, 1147):
        del device.registers[address]  # nor does module 1
    entry = await setup(hass, device)
    assert entry.state.name == "LOADED"
    assert len(hass.states.async_entity_ids("climate")) == 6
    assert hass.states.get("select.zona_1_mode").state == "home"
    assert hass.states.get("select.zona_2_mode").state == "unavailable"
    issues = ir.async_get(hass)
    issue = issues.async_get_issue(DOMAIN, f"zone_address_{entry.entry_id}")
    assert issue.translation_placeholders == {"zones": "2"}
    await hass.config_entries.async_unload(entry.entry_id)
    assert not issues.async_get_issue(DOMAIN, f"zone_address_{entry.entry_id}")


async def test_no_season_guess_without_zone(hass: HomeAssistant, device: FakeSmart365) -> None:
    entry = await setup(hass, device)
    for address in range(100, 106):
        del device.registers[address]
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "climate", "set_hvac_mode",
            {"entity_id": "climate.stanza_1", "hvac_mode": "off"}, blocking=True,
        )
    assert err.value.translation_key == "zone_unavailable"
    assert device.writes == []


async def test_diagnostics(hass: HomeAssistant, device: FakeSmart365) -> None:
    from custom_components.eurotherm_smart365.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    entry = await setup(hass, device)
    data = await async_get_config_entry_diagnostics(hass, entry)
    assert data["entry"][CONF_HOST] == "**REDACTED**"
    assert len(data["topology"]["rooms"]) == 6
    assert data["registers"]["1145"] == 300  # module 1 flow setpoint
    assert "1200" in data["registers"] and "480" not in data["registers"]
    assert data["error"] is None
    json.dumps(data)  # HA serialises it as JSON
