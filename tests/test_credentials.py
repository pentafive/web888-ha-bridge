"""The admin password in the dialogs and the log, and changing the connection."""
from __future__ import annotations

import logging
from unittest.mock import AsyncMock, patch

import pytest
import websockets
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import TextSelector
from pytest_homeassistant_custom_component.common import MockConfigEntry

import web888_client as docker_client
from custom_components.web888 import config_flow, web888_client
from custom_components.web888.const import DOMAIN

DATA = {
    "host": "192.0.2.10",
    "port": 8073,
    "password": "old-password",
    "mac": "AA:BB:CC:DD:EE:FF",
    "mode": "auto",
    "scan_interval": 30,
    "enable_channels": False,
}


@pytest.fixture
def check():
    """The connection test, which accepts everything unless told otherwise."""
    with patch.object(config_flow, "test_connection", AsyncMock(return_value=(True, ""))) as mock:
        yield mock


@pytest.fixture
def setups():
    """The real integration with a client that is always connected."""
    count = []

    async def connect(self) -> bool:
        count.append((self.host, self.port, self.password))
        self.status.connected = True
        return True

    with (
        patch.object(web888_client.Web888Client, "connect", connect),
        patch.object(web888_client.Web888Client, "disconnect", AsyncMock()),
        patch.object(web888_client.Web888Client, "fetch_http_status", AsyncMock()),
    ):
        yield count


def _browser_data(result) -> dict:
    """What the frontend fills in and sends when nothing is changed."""
    data = {}
    for key in result["data_schema"].schema:
        suggested = (key.description or {}).get("suggested_value")
        if suggested is not None:
            data[str(key)] = suggested
        elif callable(getattr(key, "default", None)):
            data[str(key)] = key.default()
    return data


def _entry(hass, **kwargs) -> MockConfigEntry:
    kwargs = {
        "title": "Web-888 (192.0.2.10)",
        "unique_id": "web888_192_0_2_10_8073",
        "data": DATA,
        **kwargs,
    }
    entry = MockConfigEntry(domain=DOMAIN, **kwargs)
    entry.add_to_hass(hass)
    return entry


async def _loaded(hass, **kwargs) -> MockConfigEntry:
    entry = _entry(hass, **kwargs)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def _send(hass, result, **values):
    result = await hass.config_entries.flow.async_configure(result["flow_id"], values)
    await hass.async_block_till_done()
    return result


async def test_options_can_be_saved_unchanged(hass: HomeAssistant) -> None:
    """Help text was sent as the value of a switch, so saving failed."""
    entry = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _browser_data(result)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        "scan_interval": 30,
        "mode": "auto",
        "enable_channels": False,
        "enable_satellites": False,
        "thermal_threshold": 70,
    }


async def test_options_show_what_was_saved(hass: HomeAssistant) -> None:
    entry = _entry(hass, options={"enable_satellites": True, "thermal_threshold": 85})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    shown = _browser_data(result)
    assert shown["enable_satellites"] is True
    assert shown["thermal_threshold"] == 85


@pytest.mark.parametrize("reconfigure", [False, True])
async def test_the_password_is_masked(hass: HomeAssistant, reconfigure: bool) -> None:
    if reconfigure:
        result = await _entry(hass).start_reconfigure_flow(hass)
        assert "old-password" not in str(_browser_data(result))
    else:
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    field = result["data_schema"].schema["password"]
    assert isinstance(field, TextSelector)
    assert field.config["type"] == "password"


async def test_sending_the_form_again_keeps_the_password(hass, check, setups) -> None:
    """Otherwise the second try would set up HTTP mode without a word."""
    check.return_value = (False, "timeout")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await _send(hass, result, host="192.0.2.10", password="hunter2")
    assert result["errors"] == {"base": "timeout"}
    check.return_value = (True, "")
    result = await _send(hass, result, **_browser_data(result))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["host"] == "192.0.2.10"
    assert result["data"]["password"] == "hunter2"


async def test_setup_without_password_or_mac(hass, check, setups) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await _send(hass, result, host="192.0.2.10")
    assert result["title"] == "Web-888 (192.0.2.10)"
    assert (result["data"]["password"], result["data"]["mac"]) == ("", "")


async def test_reconfigure_with_an_empty_password_keeps_it(hass, check, setups) -> None:
    entry = await _loaded(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await _send(hass, result, **_browser_data(result))
    assert result["reason"] == "reconfigure_successful"
    check.assert_awaited_once_with(hass, "192.0.2.10", 8073, "old-password")
    assert entry.data == DATA
    assert len(setups) == 2  # set up once, reloaded once


async def test_reconfigure_changes_everything_and_keeps_the_entities(hass, check, setups) -> None:
    entry = await _loaded(hass)
    registry = er.async_get(hass)
    before = {
        e.entity_id: e.unique_id
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert before
    result = await entry.start_reconfigure_flow(hass)
    # the MAC address field was emptied, so the browser leaves it out
    result = await _send(hass, result, host=" 192.0.2.20 ", port=8074, password="new")
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {**DATA, "host": "192.0.2.20", "port": 8074, "password": "new", "mac": ""}
    assert entry.unique_id == "web888_192_0_2_20_8074"
    assert entry.title == "Web-888 (192.0.2.20)"
    assert setups == [("192.0.2.10", 8073, "old-password"), ("192.0.2.20", 8074, "new")]
    after = {
        e.entity_id: e.unique_id
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert after == before


async def test_reconfigure_recovers_an_entry_that_is_not_loaded(hass, check, setups) -> None:
    entry = _entry(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await _send(hass, result, **{**_browser_data(result), "password": "new"})
    assert result["reason"] == "reconfigure_successful"
    assert entry.state is ConfigEntryState.LOADED
    assert setups == [("192.0.2.10", 8073, "new")]


async def test_http_mode_does_not_test_an_outdated_password(hass, check, setups) -> None:
    entry = _entry(hass, options={"mode": "http"})
    result = await entry.start_reconfigure_flow(hass)
    await _send(hass, result, host="192.0.2.20", port=8073)
    check.assert_awaited_once_with(hass, "192.0.2.20", 8073, "")
    assert entry.data["password"] == "old-password"


@pytest.mark.parametrize("shared", [False, True])
async def test_a_changed_mac_address_replaces_the_old_one(hass, check, setups, shared) -> None:
    entry = await _loaded(hass)
    devices = dr.async_get(hass)
    old, new = DATA["mac"], "02:00:00:00:00:01"
    (device,) = dr.async_entries_for_config_entry(devices, entry.entry_id)
    assert (DOMAIN, old) in device.identifiers
    if shared:
        router = MockConfigEntry(domain="router")
        router.add_to_hass(hass)
        devices.async_get_or_create(
            config_entry_id=router.entry_id, connections={("mac", old)}
        )
    foreign = {("router", "client-7")} if shared else set()
    devices.async_update_device(device.id, new_identifiers=device.identifiers | foreign)
    result = await entry.start_reconfigure_flow(hass)
    await _send(hass, result, host="192.0.2.10", port=8073, mac=new)
    after = devices.async_get(device.id)
    assert after.identifiers == {(DOMAIN, entry.entry_id), (DOMAIN, new)} | foreign
    assert ("mac", new.lower()) in after.connections
    if shared:
        # Home Assistant may keep one device for both, or one for each
        kept = dr.async_entries_for_config_entry(devices, router.entry_id)
        assert any(("mac", old.lower()) in item.connections for item in kept)
    else:
        assert after.connections == {("mac", new.lower())}


async def test_reconfigure_error_changes_nothing(hass, check) -> None:
    check.return_value = (False, "invalid_auth")
    entry = _entry(hass, title="Shack")
    result = await entry.start_reconfigure_flow(hass)
    result = await _send(hass, result, host="192.0.2.20", port=8073, password="wrong")
    assert result["errors"] == {"base": "invalid_auth"}
    assert _browser_data(result)["host"] == "192.0.2.20"
    assert "wrong" not in str(_browser_data(result))
    result = await _send(hass, result, host="192.0.2.20", port=8073, mac="nonsense")
    assert result["errors"] == {"base": "invalid_mac"}
    assert entry.data == DATA


async def test_reconfigure_keeps_a_chosen_name(hass, check, setups) -> None:
    entry = await _loaded(hass, title="Shack")
    result = await entry.start_reconfigure_flow(hass)
    await _send(hass, result, host="192.0.2.20", port=8073, mac="aa-bb-cc-dd-ee-ff")
    assert entry.title == "Shack"
    assert entry.data["mac"] == "AA:BB:CC:DD:EE:FF"


async def test_reconfigure_to_another_entrys_address_is_refused(hass, check) -> None:
    entry = _entry(hass)
    _entry(hass, unique_id="web888_192_0_2_20_8073", data={**DATA, "host": "192.0.2.20"})
    result = await entry.start_reconfigure_flow(hass)
    result = await _send(hass, result, host="192.0.2.20", port=8073)
    assert result["reason"] == "already_configured"
    assert entry.data == DATA


@pytest.mark.parametrize("client_class", [web888_client.Web888Client, docker_client.Web888Client])
async def test_debug_logging_does_not_write_passwords(
    socket_enabled, caplog, client_class
) -> None:
    """The websockets library logs each message at debug level."""
    seen = []

    async def device(ws) -> None:
        async for message in ws:
            seen.append(message)
            if "auth" in message:
                await ws.send("MSG badp=0")
                await ws.send("MSG load_adm=%7B%22admin_password%22%3A%22device-secret%22%7D")
                await ws.send("MSG load_cfg=%7B%22owner%22%3A%22device-secret%22%7D")
                await ws.send("MSG cfg_loaded")

    quiet = logging.getLogger("quiet")
    quiet.setLevel(logging.ERROR)
    caplog.set_level(logging.DEBUG)
    # also when somebody sets every logger we could have to debug
    for name in ("websockets", web888_client.ws_logger.name, docker_client.ws_logger.name):
        caplog.set_level(logging.DEBUG, logger=name)
    async with websockets.serve(device, "127.0.0.1", 0, logger=quiet) as server:
        port = server.sockets[0].getsockname()[1]
        client = client_class("127.0.0.1", port, mode="websocket", password="hunter2")
        assert await client.connect()
        await client.disconnect()
    assert "SET auth t=admin p=hunter2" in seen
    assert "Sending WebSocket authentication" in caplog.text
    assert "hunter2" not in caplog.text
    assert "device-secret" not in caplog.text
