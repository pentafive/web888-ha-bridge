"""Tests for the Docker/MQTT bridge script."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    # the shim replaces itself in sys.modules with the real client module
    return sys.modules[name]


def test_root_client_is_the_integration_client() -> None:
    """The bridge and the integration share one client implementation."""
    shim = _load("web888_client", "web888_client.py")
    assert pathlib.Path(shim.__file__).resolve() == (
        ROOT / "custom_components" / "web888" / "web888_client.py"
    )
    assert hasattr(shim, "WS_KEEPALIVE_INTERVAL")
    assert hasattr(shim.Web888Client, "fetch_http_status")


async def test_bridge_releases_the_old_connection_before_reconnecting() -> None:
    _load("web888_client", "web888_client.py")
    bridge_module = _load("web888_ha_bridge", "web888-ha-bridge.py")
    bridge = object.__new__(bridge_module.Web888Bridge)
    bridge.mode = "websocket"
    bridge.device_id = "web888_test"
    bridge.mqtt_publisher = MagicMock()
    bridge.running = True

    order: list[str] = []
    client = MagicMock()
    client.status = MagicMock(connected=False)

    async def connect() -> bool:
        order.append("connect")
        client.status.connected = True
        return True

    async def disconnect() -> None:
        order.append("disconnect")

    client.connect = AsyncMock(side_effect=connect)
    client.disconnect = AsyncMock(side_effect=disconnect)
    bridge.client = client

    naps = 0

    async def fake_sleep(_seconds: float) -> None:
        nonlocal naps
        naps += 1
        if naps >= 2:  # reconnect delay, then one scan interval
            bridge.running = False

    with patch.object(bridge_module.asyncio, "sleep", fake_sleep):
        await bridge._main_loop()

    assert order == ["disconnect", "connect"]
