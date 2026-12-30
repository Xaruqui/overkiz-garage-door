"""Tests against the real core Overkiz integration."""

from unittest.mock import patch

from pyoverkiz.enums import DataType, EventName, ExecutionState
from pyoverkiz.exceptions import BaseOverkizError
from pyoverkiz.models import (
    DeviceStateChangedEvent,
    EventState,
    ExecutionStateChangedEvent,
)
import pytest
from pytest_homeassistant.common import async_fire_time_changed

from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er

from .conftest import URL

DOMAIN = "overkiz_garage_door"


def entity(hass, key, platform):
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{URL}-{key}")


def core_cover(hass):
    return er.async_get(hass).async_get_entity_id("cover", "overkiz", URL)


def sent(client):
    return [
        (c.name, c.parameters)
        for call in client.execute_action_group.await_args_list
        for a in call.kwargs["actions"]
        for c in a.commands
    ]


def moves(client):
    return [name for name, _ in sent(client) if name != "advancedRefresh"]


async def tick(hass, freezer, clock, seconds):
    freezer.tick(seconds)
    clock[0] += seconds
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.fixture
def clock():
    now = [1000.0]
    with patch(f"custom_components.{DOMAIN}.cover.monotonic", lambda: now[0]):
        yield now


def state_event(value):
    return DeviceStateChangedEvent(
        name=EventName.DEVICE_STATE_CHANGED,
        device_url=URL,
        device_states=[
            EventState(
                name="core:OpenClosedPartialState", type=DataType.STRING, value=value
            )
        ],
    )


async def report_state(hass, freezer, clock, client, value):
    """Deliver a state. A refresh due at the same moment can delay the poll."""
    client.events = [state_event(value)]
    for _ in range(3):
        await tick(hass, freezer, clock, 2.5)
    assert not client.events


def done(exec_id):
    return ExecutionStateChangedEvent(
        name=EventName.EXECUTION_STATE_CHANGED,
        exec_id=exec_id,
        new_state=ExecutionState.COMPLETED,
        old_state=ExecutionState.IN_PROGRESS,
    )


async def test_remote_close_is_noticed(hass, freezer, clock, client, door):
    """The bug: closed with a remote control, HA kept saying open."""
    await report_state(hass, freezer, clock, client, "open")
    assert hass.states.get(core_cover(hass)).state == "open"
    client.execute_action_group.reset_mock()

    # The gateway says nothing by itself, only after it is asked
    seen_open = 0

    async def execute(**kwargs):
        client.events = [state_event("closed"), done("r1")]
        return "r1"

    client.execute_action_group.side_effect = execute
    for _ in range(20):
        await tick(hass, freezer, clock, 2)
        if hass.states.get(core_cover(hass)).state == "closed":
            break
        seen_open += 2
    assert seen_open <= 34
    assert sent(client)[0] == (
        "advancedRefresh",
        ["custom", ["core:OpenClosedPartialState"]],
    )
    assert moves(client) == []


async def test_slow_pace_when_closed(hass, freezer, clock, client, door):
    client.execute_action_group.side_effect = None
    client.execute_action_group.return_value = "x"
    for _ in range(100):
        await tick(hass, freezer, clock, 3)
    assert len(sent(client)) <= 2


async def test_no_refresh_while_moving(hass, freezer, clock, client, door):
    await report_state(hass, freezer, clock, client, "open")
    await hass.services.async_call(
        "cover", "close_cover", {"entity_id": core_cover(hass)}, blocking=True
    )
    client.execute_action_group.reset_mock()
    for _ in range(40):
        await tick(hass, freezer, clock, 2)
    assert sent(client) == []


async def test_position(hass, freezer, clock, client, door):
    cover = entity(hass, "position", "cover")
    state = hass.states.get(cover)
    assert (state.state, state.attributes["current_position"]) == ("closed", 0)
    await hass.services.async_call(
        "cover",
        "set_cover_position",
        {"entity_id": cover, "position": 30},
        blocking=True,
    )
    assert moves(client) == ["open"]
    assert hass.states.get(cover).state == "opening"
    await tick(hass, freezer, clock, 5)
    assert moves(client) == ["open"]
    client.events = [state_event("open")]
    await tick(hass, freezer, clock, 1.1)
    assert moves(client) == ["open", "stop"]
    await tick(hass, freezer, clock, 6)
    state = hass.states.get(cover)
    assert state.state == "open"
    assert 28 <= state.attributes["current_position"] <= 33
    # Back down
    await hass.services.async_call(
        "cover",
        "set_cover_position",
        {"entity_id": cover, "position": 10},
        blocking=True,
    )
    await tick(hass, freezer, clock, 4.6)
    assert moves(client) == ["open", "stop", "close", "stop"]


async def test_user_stop_cancels_planned_stop(hass, freezer, clock, client, door):
    cover = entity(hass, "position", "cover")
    await hass.services.async_call(
        "cover",
        "set_cover_position",
        {"entity_id": cover, "position": 80},
        blocking=True,
    )
    await tick(hass, freezer, clock, 4)
    await hass.services.async_call(
        "cover", "stop_cover", {"entity_id": cover}, blocking=True
    )
    await tick(hass, freezer, clock, 30)
    assert moves(client) == ["open", "stop"]


async def test_stop_is_retried(hass, freezer, clock, client, door):
    cover = entity(hass, "position", "cover")
    await hass.services.async_call(
        "cover",
        "set_cover_position",
        {"entity_id": cover, "position": 50},
        blocking=True,
    )
    client.execute_action_group.side_effect = [BaseOverkizError("x"), "s2"]
    await tick(hass, freezer, clock, 10.1)
    assert moves(client) == ["open", "stop", "stop"]


async def test_unknown_position_is_refused(hass, freezer, clock, client, door):
    await report_state(hass, freezer, clock, client, "partial")
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "cover",
            "set_cover_position",
            {"entity_id": entity(hass, "position", "cover"), "position": 50},
            blocking=True,
        )
    assert moves(client) == []


async def test_core_movement_is_followed(hass, freezer, clock, client, door):
    await hass.services.async_call(
        "cover", "open_cover", {"entity_id": core_cover(hass)}, blocking=True
    )
    cover = entity(hass, "position", "cover")
    assert hass.states.get(cover).state == "opening"
    client.events = [state_event("open")]
    await tick(hass, freezer, clock, 23)
    assert hass.states.get(cover).attributes["current_position"] == 100


async def test_survives_overkiz_reload(hass, freezer, clock, client, door, overkiz):
    await hass.config_entries.async_reload(overkiz.entry_id)
    await hass.async_block_till_done()
    assert door.runtime_data.coordinator is overkiz.runtime_data.coordinator
    await tick(hass, freezer, clock, 6)
    assert sent(client)[-1][0] == "advancedRefresh"
    assert hass.states.get(entity(hass, "refresh", "button")).state != "unavailable"


async def test_same_device_and_unload(hass, door):
    reg = er.async_get(hass)
    assert (
        reg.async_get(entity(hass, "refresh", "button")).device_id
        == reg.async_get(core_cover(hass)).device_id
    )
    assert await hass.config_entries.async_unload(door.entry_id)


async def test_flow(hass, overkiz):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device_url": URL}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entity(hass, "position", "cover") is None
    entry = result["result"]
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    base = {"interval_open": 30, "interval_closed": 300}
    flow = await hass.config_entries.options.async_configure(
        flow["flow_id"], {**base, "open_time": 15}
    )
    assert flow["errors"] == {"base": "both_times"}
    flow = await hass.config_entries.options.async_configure(
        flow["flow_id"], {**base, "open_time": 15, "close_time": 16}
    )
    await hass.async_block_till_done()
    assert entity(hass, "position", "cover")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["reason"] == "no_doors"


@pytest.mark.parametrize("report", ["open", "partial"])
async def test_late_report_keeps_estimate(hass, freezer, clock, client, door, report):
    """The motor still says closed when the door has been stopped halfway."""
    cover = entity(hass, "position", "cover")
    await hass.services.async_call(
        "cover",
        "set_cover_position",
        {"entity_id": cover, "position": 50},
        blocking=True,
    )
    await tick(hass, freezer, clock, 10.1)
    await tick(hass, freezer, clock, 3)
    await report_state(hass, freezer, clock, client, report)
    for _ in range(5):
        await tick(hass, freezer, clock, 6)
    state = hass.states.get(cover)
    assert state.state == "open"
    assert 48 <= state.attributes["current_position"] <= 53


async def test_door_that_did_not_move(hass, freezer, clock, client, door):
    """The motor keeps saying closed: the motor is right, not the estimate."""
    cover = entity(hass, "position", "cover")
    await hass.services.async_call(
        "cover", "open_cover", {"entity_id": cover}, blocking=True
    )
    for _ in range(9):
        await tick(hass, freezer, clock, 6)
    state = hass.states.get(cover)
    assert (state.state, state.attributes["current_position"]) == ("closed", 0)


async def test_opened_with_remote(hass, freezer, clock, client, door):
    await report_state(hass, freezer, clock, client, "open")
    state = hass.states.get(entity(hass, "position", "cover"))
    assert (state.state, state.attributes["current_position"]) == ("open", 100)


async def test_read_motor_data(hass, client, door):
    async def execute(**kwargs):
        client.events = [state_event("closed"), done("m1")]
        return "m1"

    client.execute_action_group.side_effect = execute

    async def no_wait(_):
        await door.runtime_data.coordinator.async_refresh()

    with patch(f"custom_components.{DOMAIN}.door.asyncio.sleep", no_wait):
        response = await hass.services.async_call(
            DOMAIN,
            "read_motor_data",
            {"config_entry_id": door.entry_id, "names": ["current_position"]},
            blocking=True,
            return_response=True,
        )
    assert response == {"core:OpenClosedPartialState": "closed"}
    assert sent(client)[-1] == ("readManufacturerData", [["current_position"]])
