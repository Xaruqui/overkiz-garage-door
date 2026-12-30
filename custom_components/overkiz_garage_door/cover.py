"""Garage door with an estimated position.

The motor only knows open, close and stop. A position is reached by letting the
door move for a part of its travel time.
"""

import asyncio
from datetime import datetime
import logging
from time import monotonic
from typing import Any

from homeassistant.components.cover import (
    ATTR_CURRENT_POSITION,
    ATTR_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.restore_state import RestoreEntity

from . import GarageDoorConfigEntry
from .const import CONF_CLOSE_TIME, CONF_OPEN_TIME
from .door import GarageDoor
from .entity import GarageDoorEntity

_LOGGER = logging.getLogger(__name__)

# Below this difference the motor would be stopped while it is still starting
MIN_MOVE = 5
SETTLE_SECONDS = 1.5
REPORT_SECONDS = 15
STOP_ATTEMPTS = 3
OPENING = {"open", "up"}
CLOSING = {"close", "down"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GarageDoorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the cover once both travel times are known."""
    open_time = float(entry.options.get(CONF_OPEN_TIME) or 0)
    close_time = float(entry.options.get(CONF_CLOSE_TIME) or 0)
    if open_time > 0 and close_time > 0:
        async_add_entities([PositionCover(entry.runtime_data, open_time, close_time)])


class PositionCover(GarageDoorEntity, CoverEntity, RestoreEntity):
    """Garage door that can be opened partially."""

    # Keep the garage class: voice assistants and HomeKit protect it more
    _attr_device_class = CoverDeviceClass.GARAGE
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )

    def __init__(self, door: GarageDoor, open_time: float, close_time: float) -> None:
        """Initialize the cover."""
        super().__init__(door, "position")
        self._times = {1: open_time, -1: close_time}
        self._position: float | None = None
        self._direction = 0
        self._started = 0.0
        self._halted = float("-inf")
        self._last_state = door.state
        self._seen: set[str] = set()
        self._cancel_stop: CALLBACK_TYPE | None = None
        self._cancel_end: CALLBACK_TYPE | None = None
        self._lock = asyncio.Lock()

    async def async_added_to_hass(self) -> None:
        """Restore the estimate, unless the motor knows better."""
        if last := await self.async_get_last_state():
            self._position = last.attributes.get(ATTR_CURRENT_POSITION)
        if self.door.is_closed:
            self._position = 0
        elif self._position == 0:
            self._position = None
        self.async_on_remove(self._cancel_timers)
        await super().async_added_to_hass()

    def _estimate(self) -> float | None:
        if self._position is None or not self._direction:
            return self._position
        moved = (monotonic() - self._started) * 100 / self._times[self._direction]
        return min(100, max(0, self._position + self._direction * moved))

    @property
    def current_cover_position(self) -> int | None:
        """Return the estimated position."""
        return None if (value := self._estimate()) is None else round(value)

    @property
    def is_closed(self) -> bool | None:
        """Return what the motor says, never the estimate."""
        if self.door.state in (None, "unknown"):
            return None
        return self.door.is_closed

    @property
    def is_opening(self) -> bool:
        """Return if the door is opening."""
        return self._direction == 1

    @property
    def is_closing(self) -> bool:
        """Return if the door is closing."""
        return self._direction == -1

    @callback
    def _cancel_timers(self) -> None:
        for cancel in (self._cancel_stop, self._cancel_end):
            if cancel:
                cancel()
        self._cancel_stop = self._cancel_end = None

    @callback
    def _begin(self, direction: int) -> None:
        """Follow a movement that has just started."""
        self._cancel_timers()
        self._position = self._estimate()
        self._direction = direction
        self._started = monotonic()
        self._cancel_end = async_call_later(
            self.hass, self._times[direction] + 2, self._travelled
        )

    @callback
    def _halt(self) -> None:
        """Freeze the estimate."""
        self._cancel_timers()
        self._position = self._estimate()
        if self._direction:
            self._halted = monotonic()
        self._direction = 0

    @callback
    def _travelled(self, _now: datetime) -> None:
        """Handle the end of the travel time."""
        self._cancel_end = None
        # From an unknown start, a whole travel still ends at the limit
        self._position = 100 if self._direction == 1 else 0
        self._halted = monotonic()
        self._direction = 0
        self._async_door_updated()

    @callback
    def _async_door_updated(self) -> None:
        """Follow movements started elsewhere and what the motor reports."""
        running = self.door.running_commands()
        new, self._seen = running - self._seen, running
        if "stop" in new:
            self._halt()
        elif new & OPENING and self._direction != 1:
            self._begin(1)
        elif new & CLOSING and self._direction != -1:
            self._begin(-1)

        state, previous = self.door.state, self._last_state
        self._last_state = state
        # Right after a movement the motor may still report its previous state
        settled = monotonic() - self._halted > REPORT_SECONDS
        if state == "closed":
            if self._direction != 1 and (previous != "closed" or settled):
                self._halt()
                self._position = 0
        elif not self._direction:
            if self._position == 0:
                # Opened with a remote control: normally all the way
                self._position = 100 if state == "open" else None
            elif state == "partial" and previous != "partial" and settled:
                self._position = None
        self.async_write_ha_state()

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Open the door."""
        async with self._lock:
            await self._move(1)

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Close the door."""
        async with self._lock:
            await self._move(-1)

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop the door."""
        # Without the lock: a stop never waits
        self._cancel_timers()
        await self._stop()

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        """Move the door to a position."""
        target = kwargs[ATTR_POSITION]
        async with self._lock:
            if target in (0, 100):
                await self._move(1 if target else -1)
                return
            if self._direction:
                await self._stop()
                await asyncio.sleep(SETTLE_SECONDS)
            if (position := self._estimate()) is None:
                raise ServiceValidationError(
                    "The position is unknown: open or close the door completely first"
                )
            if abs(target - position) < MIN_MOVE:
                return
            direction = 1 if target > position else -1
            await self._move(direction)
            seconds = abs(target - position) * self._times[direction] / 100
            self._cancel_stop = async_call_later(
                self.hass, seconds, self._async_arrived
            )

    async def _async_arrived(self, _now: datetime) -> None:
        self._cancel_stop = None
        try:
            await self._stop()
        except HomeAssistantError:
            _LOGGER.exception("The garage door could not be stopped at its position")

    async def _move(self, direction: int) -> None:
        self._cancel_timers()
        await self.door.async_execute("open" if direction == 1 else "close")
        # Sending it notified the listeners, which already follow the movement,
        # except when the same command was still running
        if self._direction != direction or self._cancel_end is None:
            self._begin(direction)
        self.async_write_ha_state()

    async def _stop(self) -> None:
        for attempt in range(1, STOP_ATTEMPTS + 1):
            try:
                await self.door.async_execute("stop")
                break
            except HomeAssistantError:
                if attempt == STOP_ATTEMPTS:
                    raise
        self._halt()
        self.async_write_ha_state()
