"""Tests for sensor state classes and the options flow."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.sensor import SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.web888 import sensor as sensor_module
from custom_components.web888.const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

# Values that go down on a healthy device: sums of per-session counts that
# reset when a channel restarts, and an error gauge that hovers.
NOT_COUNTERS = {
    "total_decodes",
    "ft8_total_decodes",
    "wspr_total_decodes",
    # the server sums these two over the channels active right now
    "sequence_errors",
    "audio_underruns",
}
# Device-wide counters that only reset on restart
COUNTERS = {
    "uptime",
    "adc_overflow",
    "audio_dropped",
    "realtime_errors",
}


def _descriptions() -> dict[str, object]:
    found: dict[str, object] = {}
    for value in vars(sensor_module).values():
        if isinstance(value, tuple):
            for item in value:
                key = getattr(item, "key", None)
                if key:
                    found[key] = item
    return found


@pytest.mark.parametrize("key", sorted(NOT_COUNTERS))
def test_non_counters_are_measurements(key: str) -> None:
    assert _descriptions()[key].state_class is SensorStateClass.MEASUREMENT


@pytest.mark.parametrize("key", sorted(COUNTERS))
def test_real_counters_stay_total_increasing(key: str) -> None:
    assert _descriptions()[key].state_class is SensorStateClass.TOTAL_INCREASING


def test_no_other_total_increasing_sensors() -> None:
    total_increasing = {
        key
        for key, d in _descriptions().items()
        if getattr(d, "state_class", None) is SensorStateClass.TOTAL_INCREASING
    }
    assert total_increasing == COUNTERS


def test_channel_decoded_sensor_is_a_measurement() -> None:
    """Per-channel decode counts reset when the channel restarts."""
    coordinator = MagicMock()
    coordinator.entry.entry_id = "entry1"
    sensor = sensor_module.Web888ChannelDecodedSensor(coordinator, 0)
    assert sensor.state_class is SensorStateClass.MEASUREMENT


async def test_options_flow_opens_and_saves(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_HOST: "192.0.2.10", CONF_PORT: 8073}
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    schema = result["data_schema"].schema
    (key,) = [k for k in schema if k == CONF_SCAN_INTERVAL]
    assert key.default() == DEFAULT_SCAN_INTERVAL

    defaults = {str(k): k.default() for k in schema}
    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"], {**defaults, CONF_SCAN_INTERVAL: 90}
    )
    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SCAN_INTERVAL] == 90

    # opening it again shows what was saved, not the built-in default
    result3 = await hass.config_entries.options.async_init(entry.entry_id)
    (key,) = [k for k in result3["data_schema"].schema if k == CONF_SCAN_INTERVAL]
    assert key.default() == 90


async def test_options_flow_falls_back_to_setup_values(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "192.0.2.10", CONF_PORT: 8073, CONF_SCAN_INTERVAL: 75},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    (key,) = [k for k in result["data_schema"].schema if k == CONF_SCAN_INTERVAL]
    assert key.default() == 75


class _StatusResponse:
    status = 200

    async def text(self) -> str:
        return "status=active\noffline=no\nusers=1\n"

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc) -> None:
        return None


class _Session:
    def __init__(self, *_args, **_kwargs) -> None:
        pass

    def get(self, _url: str, **_kwargs) -> _StatusResponse:
        return _StatusResponse()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc) -> None:
        return None


@pytest.mark.parametrize(
    ("connect_result", "expected"),
    [(True, (True, "")), (False, (False, "invalid_auth")), ("hang", (False, "timeout"))],
)
async def test_connection_check_always_releases_the_admin_connection(
    connect_result, expected
) -> None:
    """Also on a timeout, so a failed setup does not hold the device's admin slot."""
    from custom_components.web888 import config_flow, web888_client

    disconnect = AsyncMock()

    async def connect(_self) -> bool:
        if connect_result == "hang":
            await asyncio.sleep(3600)
        return connect_result

    with (
        patch.object(config_flow.aiohttp, "ClientSession", _Session),
        patch.object(web888_client.Web888Client, "connect", connect),
        patch.object(web888_client.Web888Client, "disconnect", disconnect),
        patch.object(config_flow, "CONNECTION_TIMEOUT", 0.05),
    ):
        result = await config_flow.test_connection("192.0.2.10", 8073, "pw")

    assert result[0] is expected[0]
    if not expected[0]:
        assert result[1] == expected[1]
    disconnect.assert_awaited_once()
