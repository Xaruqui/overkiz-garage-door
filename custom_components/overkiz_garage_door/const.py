"""Constants for the Overkiz Garage Door integration."""

from typing import Final

DOMAIN: Final = "overkiz_garage_door"
OVERKIZ_DOMAIN: Final = "overkiz"

CONF_DEVICE_URL: Final = "device_url"
CONF_INTERVAL_OPEN: Final = "interval_open"
CONF_INTERVAL_CLOSED: Final = "interval_closed"
CONF_OPEN_TIME: Final = "open_time"
CONF_CLOSE_TIME: Final = "close_time"

DEFAULT_INTERVAL_OPEN: Final = 30
DEFAULT_INTERVAL_CLOSED: Final = 300

SERVICE_READ_MOTOR_DATA: Final = "read_motor_data"
ATTR_NAMES: Final = "names"

# The state a garage door reports depends on its motor
OPEN_CLOSED_STATES: Final = (
    "core:OpenClosedPartialState",
    "core:OpenClosedUnknownState",
    "core:OpenClosedState",
)
READABLE_DATA_ATTRIBUTE: Final = "core:SupportedReadableManufacturerData"
CMD_REFRESH: Final = "advancedRefresh"
CMD_READ_DATA: Final = "readManufacturerData"
MOVE_COMMANDS: Final = frozenset(
    {"open", "close", "up", "down", "partialPosition", "setClosure", "cycle"}
)
