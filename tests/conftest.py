"""Test fixtures: the real core Overkiz integration with a fake client."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from pyoverkiz.converter import converter
from pyoverkiz.enums import APIType
from pyoverkiz.models import Setup
import pytest
from pytest_homeassistant.common import MockConfigEntry

URL = "io://1234-1234-6233/7433515"


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    """Enable custom integrations."""


@pytest.fixture
def client():
    """Return a fake Overkiz client."""
    setup = converter.structure(
        json.loads((Path(__file__).parent / "fixtures/setup.json").read_text()), Setup
    )
    mock = MagicMock()
    mock.server_config = MagicMock(
        api_type=APIType.LOCAL, manufacturer="Somfy", configuration_url=None
    )
    mock.events = []

    async def fetch():
        events, mock.events = mock.events, []
        return events

    ids = iter(range(1000))
    mock.login = AsyncMock(return_value=True)
    mock.get_setup = AsyncMock(return_value=setup)
    mock.get_devices = AsyncMock(return_value=setup.devices)
    mock.get_action_groups = AsyncMock(return_value=[])
    mock.fetch_events = AsyncMock(side_effect=fetch)
    mock.execute_action_group = AsyncMock(side_effect=lambda **_: f"e{next(ids)}")
    return mock


@pytest.fixture
async def overkiz(hass, client):
    """Set up the core integration."""
    entry = MockConfigEntry(
        domain="overkiz",
        unique_id="1234-1234-6233",
        minor_version=9,
        data={
            "host": "gateway-1234-1234-6233.local:8443",
            "token": "test",
            "verify_ssl": True,
            "hub": "somfy_europe",
            "api_type": "local",
        },
    )
    entry.add_to_hass(hass)
    with patch(
        "homeassistant.components.overkiz.create_local_client", return_value=client
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        yield entry


@pytest.fixture
async def door(hass, overkiz):
    """Set up this integration with travel times of 20 seconds."""
    entry = MockConfigEntry(
        domain="overkiz_garage_door",
        title="Garage",
        unique_id=URL,
        data={"device_url": URL},
        options={"open_time": 20, "close_time": 20},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
