"""Access to a garage door owned by the core Overkiz integration.

Nothing is cached from the Overkiz config entry: it is replaced on every reload.
"""

import asyncio
from collections.abc import Callable
from datetime import datetime
import logging
from typing import Any

from aiohttp import ClientError
from pyoverkiz.exceptions import BaseOverkizError
from pyoverkiz.models import Action, Command, Device

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later

from .const import (
    CMD_READ_DATA,
    CMD_REFRESH,
    MOVE_COMMANDS,
    OPEN_CLOSED_STATES,
    OVERKIZ_DOMAIN,
    READABLE_DATA_ATTRIBUTE,
)

_LOGGER = logging.getLogger(__name__)


def open_closed_state_name(device: Device) -> str | None:
    """Return the name of the open/closed state this door reports."""
    return next((name for name in OPEN_CLOSED_STATES if name in device.states), None)


def supported_doors(hass: HomeAssistant) -> dict[str, tuple[ConfigEntry, Device]]:
    """Return the doors that can be asked for their state, by device URL."""
    return {
        url: (entry, device)
        for entry in hass.config_entries.async_entries(OVERKIZ_DOMAIN)
        if entry.state is ConfigEntryState.LOADED
        for url, device in entry.runtime_data.coordinator.data.items()
        if device.ui_class in ("GarageDoor", "Gate")
        and device.supports_command(CMD_REFRESH)
        and open_closed_state_name(device)
    }


class GarageDoor:
    """A garage door whose motor is regularly asked for its real state."""

    def __init__(
        self,
        hass: HomeAssistant,
        overkiz_entry: ConfigEntry,
        device_url: str,
        interval_open: int,
        interval_closed: int,
    ) -> None:
        """Initialize the door."""
        self.hass = hass
        self.overkiz_entry = overkiz_entry
        self.device_url = device_url
        self._interval_open = interval_open
        self._interval_closed = interval_closed
        self._cancel_timer: CALLBACK_TYPE | None = None
        self._was_closed = self.is_closed
        self._failing = False

    @property
    def coordinator(self) -> Any | None:
        """Return the Overkiz coordinator while Overkiz is loaded."""
        if self.overkiz_entry.state is not ConfigEntryState.LOADED:
            return None
        return self.overkiz_entry.runtime_data.coordinator

    @property
    def device(self) -> Device | None:
        """Return the Overkiz device."""
        if (coordinator := self.coordinator) is None:
            return None
        return coordinator.data.get(self.device_url)

    @property
    def state(self) -> str | None:
        """Return the last state the motor reported."""
        if (device := self.device) is None or not (
            name := open_closed_state_name(device)
        ):
            return None
        return str(device.states[name].value)

    @property
    def is_closed(self) -> bool:
        """Return if the motor last reported the door as closed."""
        return self.state == "closed"

    def running_commands(self) -> set[str]:
        """Return the commands Overkiz is executing on this door."""
        if (coordinator := self.coordinator) is None:
            return set()
        return {
            command.command_name
            for commands in coordinator.executions.values()
            for command in commands
            if command.device_url == self.device_url
        }

    @callback
    def async_start(self) -> Callable[[], None]:
        """Start asking for the state. Returns a function to stop."""
        remove_listener = self.coordinator.async_add_listener(self._async_updated)
        self._schedule(5)

        @callback
        def stop() -> None:
            remove_listener()
            if self._cancel_timer:
                self._cancel_timer()
                self._cancel_timer = None

        return stop

    @callback
    def _async_updated(self) -> None:
        """Switch to the matching pace as soon as the door opens or closes."""
        if (closed := self.is_closed) != self._was_closed:
            self._was_closed = closed
            self._schedule()

    @callback
    def _schedule(self, delay: float | None = None) -> None:
        if self._cancel_timer:
            self._cancel_timer()
        if delay is None:
            delay = self._interval_closed if self.is_closed else self._interval_open
        self._cancel_timer = async_call_later(self.hass, delay, self._async_timer)

    async def _async_timer(self, _now: datetime) -> None:
        self._cancel_timer = None
        # Schedule first, so stopping during the request also stops the next one
        self._schedule()
        # Never talk to the motor while it executes a movement
        if self.device is None or self.running_commands() & MOVE_COMMANDS:
            return
        try:
            await self.async_refresh()
        except HomeAssistantError as err:
            if not self._failing:
                _LOGGER.warning("Could not ask the garage door for its state: %s", err)
            self._failing = True
        else:
            self._failing = False

    async def async_refresh(self) -> None:
        """Ask the motor for its real state. This does not move the door."""
        device = self.device
        name = open_closed_state_name(device) if device else None
        await self.async_execute(CMD_REFRESH, "custom", [name])

    async def async_execute(self, command: str, *parameters: Any) -> None:
        """Send a command and follow it with the Overkiz coordinator."""
        if (coordinator := self.coordinator) is None or self.device is None:
            raise HomeAssistantError("The Overkiz integration is not available")
        actions = [
            Action(
                device_url=self.device_url,
                commands=[Command(name=command, parameters=list(parameters))],
            )
        ]
        try:
            exec_id = await coordinator.client.execute_action_group(
                label="Home Assistant", actions=actions
            )
        except (BaseOverkizError, ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"{command} failed: {err}") from err
        coordinator.async_execution_started(exec_id, actions)

    async def async_read_motor_data(self, names: list[str]) -> dict[str, Any]:
        """Read internal values of the motor. This does not move the door."""
        if (device := self.device) is None:
            raise HomeAssistantError("The Overkiz integration is not available")
        readable = device.attributes.get_value(READABLE_DATA_ATTRIBUTE) or []
        if unknown := set(names) - set(readable):
            raise HomeAssistantError(
                f"Not readable: {sorted(unknown)}. Readable: {sorted(readable)}"
            )
        before = {state.name: state for state in device.states.values()}
        await self.async_execute(CMD_READ_DATA, names)
        for _ in range(20):
            await asyncio.sleep(1)
            if CMD_READ_DATA not in self.running_commands():
                break
        if (device := self.device) is None:
            return {}
        # Every update replaces the state object, also when the value is equal
        return {
            state.name: state.value
            for state in device.states.values()
            if before.get(state.name) is not state
        }
