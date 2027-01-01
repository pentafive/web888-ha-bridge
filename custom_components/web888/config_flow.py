"""Config flow for Web-888 SDR Monitor integration."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_ENABLE_CHANNELS,
    CONF_ENABLE_SATELLITES,
    CONF_HOST,
    CONF_MAC,
    CONF_MODE,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_THERMAL_THRESHOLD,
    CONNECTION_TIMEOUT,
    DEFAULT_ENABLE_CHANNELS,
    DEFAULT_ENABLE_SATELLITES,
    DEFAULT_MODE,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_THERMAL_THRESHOLD,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    MODE_AUTO,
    MODE_HTTP,
    MODE_WEBSOCKET,
)

_LOGGER = logging.getLogger(__name__)

# MAC address validation pattern
MAC_REGEX = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})$")

PASSWORD_FIELD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

# The password and MAC address have no default: Home Assistant would put a
# default back when the field is emptied.
CONNECTION_FIELDS = {
    vol.Required(CONF_HOST): str,
    vol.Optional(CONF_PORT, default=DEFAULT_PORT): vol.Coerce(int),
    vol.Optional(CONF_PASSWORD): PASSWORD_FIELD,
    vol.Optional(CONF_MAC): str,
}

USER_SCHEMA = vol.Schema(
    {
        **CONNECTION_FIELDS,
        vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): vol.All(
            vol.Coerce(int),
            vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
        ),
        vol.Optional(CONF_ENABLE_CHANNELS, default=DEFAULT_ENABLE_CHANNELS): bool,
    }
)

RECONFIGURE_SCHEMA = vol.Schema(CONNECTION_FIELDS)


def entry_unique_id(host: str, port: int) -> str:
    """Return the unique ID of the entry for this address."""
    return f"web888_{host.replace('.', '_')}_{port}"


def entry_title(host: str) -> str:
    """Return the name a new entry gets."""
    return f"Web-888 ({host})"


def format_mac(mac: str) -> str:
    """Return the MAC address the way it is stored."""
    return mac.strip().upper().replace("-", ":")


def validate_mac(mac: str) -> str | None:
    """Validate MAC address format. Empty is valid."""
    mac = mac.strip()
    if mac and not MAC_REGEX.match(mac):
        return "invalid_mac"
    return None


async def test_connection(
    hass: HomeAssistant, host: str, port: int, password: str = ""
) -> tuple[bool, str]:
    """Test connection to Web-888 SDR.

    Returns (success, error_key) tuple.
    """
    # First test HTTP connection (always available)
    url = f"http://{host}:{port}/status"
    try:
        async with async_get_clientsession(hass).get(
            url, timeout=aiohttp.ClientTimeout(total=CONNECTION_TIMEOUT)
        ) as resp:
            if resp.status != 200:
                return False, "cannot_connect"
            # Parse status to verify it's a Web-888
            # v1.2.1: Use OR - require BOTH fields present (stricter validation)
            text = await resp.text()
            if "offline=" not in text.lower() or "users=" not in text.lower():
                return False, "not_web888"
    except TimeoutError:
        return False, "timeout"
    except aiohttp.ClientError:
        return False, "cannot_connect"
    except Exception:  # noqa: BLE001
        return False, "unknown"

    # If password provided, test WebSocket auth
    if password:
        try:
            from .web888_client import Web888Client

            client = Web888Client(host, port, mode="websocket", password=password)
            try:
                if not await asyncio.wait_for(
                    client.connect(), timeout=CONNECTION_TIMEOUT
                ):
                    return False, "invalid_auth"
            finally:
                # v1.2.3: also on a timeout, or the test connection keeps the
                # device's admin slot until the server expires it
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(
                        client.disconnect(), timeout=CONNECTION_TIMEOUT
                    )
        except TimeoutError:
            return False, "timeout"
        except ImportError:
            # v1.2.1: If client module fails to import, we can't validate auth
            _LOGGER.error("Could not import web888_client for auth test")
            return False, "unknown"
        except Exception:  # noqa: BLE001
            return False, "invalid_auth"

    return True, ""


@callback
def forget_mac(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the MAC address from the device; setting up adds the current one."""
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        changes: dict[str, Any] = {
            "new_identifiers": {
                item
                for item in device.identifiers
                if not (item[0] == DOMAIN and MAC_REGEX.match(item[1]))
            }
        }
        if device.config_entries == {entry.entry_id}:
            # On a shared device, the address may belong to the other integration
            changes["new_connections"] = set()
        registry.async_update_device(device.id, **changes)


class Web888ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Web-888 SDR Monitor."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input.get(CONF_PORT, DEFAULT_PORT)
            password = user_input.get(CONF_PASSWORD, "")
            mac = user_input.get(CONF_MAC, "").strip()

            # Validate MAC format
            if error := validate_mac(mac):
                errors["base"] = error
            else:
                # Test connection
                success, error = await test_connection(
                    self.hass, host, port, password
                )
                if not success:
                    errors["base"] = error
                else:
                    await self.async_set_unique_id(entry_unique_id(host, port))
                    self._abort_if_unique_id_configured()

                    return self.async_create_entry(
                        title=entry_title(host),
                        data={
                            CONF_HOST: host,
                            CONF_PORT: port,
                            CONF_PASSWORD: password,
                            CONF_MAC: format_mac(mac),
                            CONF_MODE: DEFAULT_MODE,
                            CONF_SCAN_INTERVAL: user_input.get(
                                CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
                            ),
                            CONF_ENABLE_CHANNELS: user_input.get(
                                CONF_ENABLE_CHANNELS, DEFAULT_ENABLE_CHANNELS
                            ),
                        },
                    )

        # After an error the form keeps what was typed, the password included:
        # sent again without it, the form would set up HTTP mode unnoticed.
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Change the address or the password of a receiver that is set up."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        shown = {
            CONF_HOST: entry.data[CONF_HOST],
            CONF_PORT: entry.data.get(CONF_PORT, DEFAULT_PORT),
            CONF_MAC: entry.data.get(CONF_MAC, ""),
        }

        if user_input is not None:
            shown = {k: v for k, v in user_input.items() if k != CONF_PASSWORD}
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            mac = user_input.get(CONF_MAC, "").strip()
            # A password that is left empty stays as it is
            password = user_input.get(CONF_PASSWORD) or entry.data.get(CONF_PASSWORD, "")
            unique_id = entry_unique_id(host, port)
            other = self.hass.config_entries.async_entry_for_domain_unique_id(
                DOMAIN, unique_id
            )
            if other and other.entry_id != entry.entry_id:
                return self.async_abort(reason="already_configured")

            if error := validate_mac(mac):
                errors["base"] = error
            else:
                # HTTP mode does not use a stored password, so it may be outdated
                mode = entry.options.get(CONF_MODE, entry.data.get(CONF_MODE))
                tried = user_input.get(CONF_PASSWORD, "") if mode == MODE_HTTP else password
                success, error = await test_connection(
                    self.hass, host, port, tried
                )
                if not success:
                    errors["base"] = error
                else:
                    if format_mac(mac) != entry.data.get(CONF_MAC, ""):
                        forget_mac(self.hass, entry)
                    # Reload exactly once. The update listener does it when the
                    # entry changed; its reload can remove the listener before
                    # the update call returns, so look for it first.
                    had_listener = bool(entry.update_listeners)
                    renamed = entry.title != entry_title(entry.data[CONF_HOST])
                    changed = self.hass.config_entries.async_update_entry(
                        entry,
                        unique_id=unique_id,
                        title=entry.title if renamed else entry_title(host),
                        data={
                            **entry.data,
                            CONF_HOST: host,
                            CONF_PORT: port,
                            CONF_PASSWORD: password,
                            CONF_MAC: format_mac(mac),
                        },
                    )
                    if not (changed and had_listener):
                        self.hass.config_entries.async_schedule_reload(entry.entry_id)
                    return self.async_abort(reason="reconfigure_successful")

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(RECONFIGURE_SCHEMA, shown),
            errors=errors,
        )

    @classmethod
    @callback
    def async_get_options_flow(cls, config_entry: ConfigEntry) -> OptionsFlow:  # noqa: ARG003
        """Get the options flow for this handler."""
        return Web888OptionsFlow()


class Web888OptionsFlow(OptionsFlow):
    """Handle options flow for Web-888 SDR Monitor.

    Home Assistant provides `self.config_entry`.
    """

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        # Get current values (self.config_entry is provided by Home Assistant)
        entry = self.config_entry
        current = {
            CONF_SCAN_INTERVAL: entry.options.get(
                CONF_SCAN_INTERVAL,
                entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ),
            CONF_MODE: entry.options.get(
                CONF_MODE,
                entry.data.get(CONF_MODE, DEFAULT_MODE),
            ),
            CONF_ENABLE_CHANNELS: entry.options.get(
                CONF_ENABLE_CHANNELS,
                entry.data.get(CONF_ENABLE_CHANNELS, DEFAULT_ENABLE_CHANNELS),
            ),
            # v1.1.0: New options
            CONF_ENABLE_SATELLITES: entry.options.get(
                CONF_ENABLE_SATELLITES,
                entry.data.get(CONF_ENABLE_SATELLITES, DEFAULT_ENABLE_SATELLITES),
            ),
            CONF_THERMAL_THRESHOLD: entry.options.get(
                CONF_THERMAL_THRESHOLD,
                entry.data.get(CONF_THERMAL_THRESHOLD, DEFAULT_THERMAL_THRESHOLD),
            ),
        }

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=current[CONF_SCAN_INTERVAL],
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    ),
                    vol.Optional(
                        CONF_MODE,
                        default=current[CONF_MODE],
                    ): vol.In(
                        {
                            MODE_AUTO: "Auto (WebSocket if password, else HTTP)",
                            MODE_HTTP: "HTTP only (no authentication)",
                            MODE_WEBSOCKET: "WebSocket (requires password)",
                        }
                    ),
                    vol.Optional(
                        CONF_ENABLE_CHANNELS,
                        default=current[CONF_ENABLE_CHANNELS],
                    ): bool,
                    # v1.1.0: New options
                    vol.Optional(
                        CONF_ENABLE_SATELLITES,
                        default=current[CONF_ENABLE_SATELLITES],
                    ): bool,
                    vol.Optional(
                        CONF_THERMAL_THRESHOLD,
                        default=current[CONF_THERMAL_THRESHOLD],
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=50, max=100),
                    ),
                }
            ),
        )
