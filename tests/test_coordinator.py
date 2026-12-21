"""Tests for the Web-888 coordinator's reconnect handling."""
from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.web888.const import (
    CONF_HOST,
    CONF_MODE,
    CONF_PASSWORD,
    CONF_PORT,
    DOMAIN,
    MODE_WEBSOCKET,
    RECONNECT_BACKOFF_BASE,
    STABLE_CONNECTION_SECONDS,
)
from custom_components.web888.coordinator import Web888Coordinator
from custom_components.web888.web888_client import Web888Status

WARNING_TEXT = "will reconnect with backoff"
real_sleep = asyncio.sleep  # the `sleeps` fixture replaces asyncio.sleep in the coordinator


@pytest.fixture
def coordinator(hass: HomeAssistant) -> Web888Coordinator:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: "192.0.2.10",
            CONF_PORT: 8073,
            CONF_PASSWORD: "pw",
            CONF_MODE: MODE_WEBSOCKET,
        },
    )
    entry.add_to_hass(hass)
    coord = Web888Coordinator(hass, entry)
    client = MagicMock()
    client.status = Web888Status(mode=MODE_WEBSOCKET)

    async def connect() -> bool:
        client.status.connected = True
        return True

    async def disconnect() -> None:
        client.status.connected = False

    client.connect = AsyncMock(side_effect=connect)
    client.disconnect = AsyncMock(side_effect=disconnect)
    client.last_message_time = 0.0
    coord._client = client
    return coord


@pytest.fixture
def sleeps() -> list[float]:
    """Record backoff sleeps instead of waiting for them."""
    recorded: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        recorded.append(seconds)

    with patch("custom_components.web888.coordinator.asyncio.sleep", fake_sleep):
        yield recorded


def _warnings(caplog: pytest.LogCaptureFixture) -> int:
    return sum(
        1
        for r in caplog.records
        if r.levelno == logging.WARNING and WARNING_TEXT in r.getMessage()
    )


class Clock:
    """The monotonic clock, moved by hand."""

    def __init__(self) -> None:
        self.now = 1_000_000.0

    def time(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    c = Clock()
    with patch("custom_components.web888.coordinator.time.monotonic", c.time):
        yield c


async def _drop_after(
    coordinator: Web888Coordinator, clock: Clock, lived: float, noticed_after: float = 5.0
) -> None:
    """The link carries its last message `lived` seconds after connecting, then dies.

    The coordinator notices `noticed_after` seconds later, on its next update.
    """
    connected_at = clock.now
    coordinator._client.last_message_time = connected_at + lived
    clock.now = connected_at + lived + noticed_after
    coordinator._client.status.connected = False
    await coordinator._async_update_data()


async def test_flapping_link_warns_once_and_backs_off(
    coordinator: Web888Coordinator,
    sleeps: list[float],
    clock: Clock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Reconnects that succeed only briefly must not reset the failure count."""
    await coordinator._async_update_data()
    assert coordinator._connected is True

    for _ in range(4):
        await _drop_after(coordinator, clock, lived=30)

    assert coordinator._consecutive_failures == 4
    assert _warnings(caplog) == 1
    base = RECONNECT_BACKOFF_BASE
    assert sleeps == [base, base * 2, base * 4, base * 8]
    # the old socket and tasks are released before every reconnect
    assert coordinator._client.disconnect.await_count == 4


async def test_stable_connection_starts_a_fresh_count(
    coordinator: Web888Coordinator,
    sleeps: list[float],
    clock: Clock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await coordinator._async_update_data()
    for _ in range(3):
        await _drop_after(coordinator, clock, lived=30)
    assert coordinator._consecutive_failures == 3

    await _drop_after(coordinator, clock, lived=STABLE_CONNECTION_SECONDS + 1)

    assert coordinator._consecutive_failures == 1
    assert _warnings(caplog) == 2
    assert sleeps[-1] == RECONNECT_BACKOFF_BASE


async def test_connection_just_short_of_stable_keeps_counting(
    coordinator: Web888Coordinator, sleeps: list[float], clock: Clock
) -> None:
    await coordinator._async_update_data()
    await _drop_after(coordinator, clock, lived=30)
    await _drop_after(coordinator, clock, lived=STABLE_CONNECTION_SECONDS - 5)

    assert coordinator._consecutive_failures == 2


async def test_drop_noticed_late_is_still_a_flap(
    coordinator: Web888Coordinator, sleeps: list[float], clock: Clock
) -> None:
    """With a long scan interval the drop is noticed minutes after it happened."""
    await coordinator._async_update_data()
    for _ in range(3):
        # dies 5 s after connecting, noticed at the next 300 s scan
        await _drop_after(coordinator, clock, lived=5, noticed_after=295)

    assert coordinator._consecutive_failures == 3
    assert sleeps == [RECONNECT_BACKOFF_BASE, RECONNECT_BACKOFF_BASE * 2, RECONNECT_BACKOFF_BASE * 4]


async def test_updates_while_connected_do_not_restart_the_lifetime(
    coordinator: Web888Coordinator, sleeps: list[float], clock: Clock
) -> None:
    """The lifetime runs from the connect, not from the most recent update."""
    await coordinator._async_update_data()
    await _drop_after(coordinator, clock, lived=30)
    assert coordinator._consecutive_failures == 1
    connected_at = clock.now

    for _ in range(8):  # healthy polls, 30 s apart
        clock.now += 30
        coordinator._client.last_message_time = clock.now
        await coordinator._async_update_data()
    assert clock.now - connected_at > STABLE_CONNECTION_SECONDS

    clock.now += 5
    coordinator._client.status.connected = False
    await coordinator._async_update_data()

    assert coordinator._consecutive_failures == 1  # reset to 0, then this drop


async def test_failed_connect_counts_and_logs_no_traceback(
    coordinator: Web888Coordinator, sleeps: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    coordinator._client.connect = AsyncMock(return_value=False)

    for expected in (1, 2, 3):
        with pytest.raises(UpdateFailed, match="Failed to connect"):
            await coordinator._async_update_data()
        assert coordinator._consecutive_failures == expected
        assert coordinator._connected is False

    # first attempt has no backoff; later ones grow
    assert sleeps == [RECONNECT_BACKOFF_BASE, RECONNECT_BACKOFF_BASE * 2]
    assert not any(r.exc_info for r in caplog.records)


async def test_connect_timeout_counts_and_closes_client(
    coordinator: Web888Coordinator, sleeps: list[float]
) -> None:
    coordinator._client.connect = AsyncMock(side_effect=TimeoutError)

    with pytest.raises(UpdateFailed, match="Timeout connecting"):
        await coordinator._async_update_data()

    assert coordinator._consecutive_failures == 1
    coordinator._client.disconnect.assert_awaited_once()


async def test_close_client_swallows_errors(coordinator: Web888Coordinator) -> None:
    coordinator._client.disconnect = AsyncMock(side_effect=RuntimeError("boom"))
    await coordinator._async_close_client()  # must not raise


async def test_backoff_is_capped(coordinator: Web888Coordinator, sleeps: list[float], clock: Clock) -> None:
    await coordinator._async_update_data()
    for _ in range(7):
        await _drop_after(coordinator, clock, lived=30)

    assert sleeps == [10, 20, 40, 80, 160, 300, 300]


async def test_slow_connect_is_cut_off(coordinator: Web888Coordinator, sleeps: list[float]) -> None:
    """connect() is really bounded by CONNECTION_TIMEOUT, not just mocked to time out."""

    async def never_returns() -> bool:
        await real_sleep(3600)
        return True

    coordinator._client.connect = AsyncMock(side_effect=never_returns)
    with (
        patch("custom_components.web888.coordinator.CONNECTION_TIMEOUT", 0.05),
        pytest.raises(UpdateFailed, match="Timeout connecting"),
    ):
        await asyncio.wait_for(coordinator._async_update_data(), timeout=3)
    assert coordinator._consecutive_failures == 1


async def test_error_while_connected_counts_and_closes(
    coordinator: Web888Coordinator, sleeps: list[float], clock: Clock
) -> None:
    """An exception during an update is a lost connection like any other."""
    await coordinator._async_update_data()
    assert coordinator._connected is True
    coordinator._client.last_message_time = clock.now + 30
    clock.now += 35

    with (
        patch.object(coordinator, "_parse_snr", side_effect=RuntimeError("boom")),
        pytest.raises(UpdateFailed),
    ):
        await coordinator._async_update_data()

    assert coordinator._connected is False
    assert coordinator._consecutive_failures == 1
    coordinator._client.disconnect.assert_awaited_once()

    # the next update reconnects, with backoff, on a clean client
    await coordinator._async_update_data()
    assert coordinator._connected is True
    assert sleeps == [RECONNECT_BACKOFF_BASE]


async def test_shutdown_stops_refreshing_and_closes_the_client(
    coordinator: Web888Coordinator,
) -> None:
    await coordinator._async_update_data()

    await coordinator.async_shutdown()
    await coordinator.async_shutdown()  # Home Assistant may call it twice

    assert coordinator._shutdown_requested is True
    assert coordinator._connected is False
    assert coordinator._client.disconnect.await_count == 2


async def test_shutdown_survives_a_failing_disconnect(coordinator: Web888Coordinator) -> None:
    coordinator._client.disconnect = AsyncMock(side_effect=RuntimeError("socket gone"))
    await coordinator.async_shutdown()  # must not raise, or the entry cannot unload


async def test_cleanup_gives_up_on_a_hanging_disconnect(coordinator: Web888Coordinator) -> None:
    async def never_returns() -> None:
        await real_sleep(3600)

    coordinator._client.disconnect = AsyncMock(side_effect=never_returns)
    with patch("custom_components.web888.coordinator.CONNECTION_TIMEOUT", 0.05):
        await asyncio.wait_for(coordinator._async_close_client(), timeout=2)


async def test_no_reconnect_after_shutdown_during_backoff(
    coordinator: Web888Coordinator, clock: Clock
) -> None:
    """A refresh that was waiting in backoff when the entry unloaded must not reconnect."""
    await coordinator._async_update_data()
    connects_before = coordinator._client.connect.await_count

    async def unload_while_sleeping(_seconds: float) -> None:
        await coordinator.async_shutdown()

    coordinator._client.last_message_time = clock.now + 30
    clock.now += 35
    coordinator._client.status.connected = False
    with (
        patch("custom_components.web888.coordinator.asyncio.sleep", unload_while_sleeping),
        pytest.raises(UpdateFailed, match="shutting down"),
    ):
        await coordinator._async_update_data()

    assert coordinator._client.connect.await_count == connects_before
    assert coordinator._connected is False


# ---------- v1.2.4 ----------


async def test_failed_connect_releases_the_client(
    coordinator: Web888Coordinator, sleeps: list[float]
) -> None:
    coordinator._client.connect = AsyncMock(return_value=False)
    with pytest.raises(UpdateFailed, match="Failed to connect"):
        await coordinator._async_update_data()
    coordinator._client.disconnect.assert_awaited_once()
    assert coordinator._connected is False
    assert coordinator._consecutive_failures == 1


async def test_unload_during_connect_does_not_keep_the_link(
    coordinator: Web888Coordinator, sleeps: list[float]
) -> None:
    async def connect_while_unloading() -> bool:
        coordinator._closing = True  # async_shutdown ran while the connect was in flight
        coordinator._client.status.connected = True
        return True

    coordinator._client.connect = AsyncMock(side_effect=connect_while_unloading)
    with pytest.raises(UpdateFailed, match="shutting down"):
        await coordinator._async_update_data()
    coordinator._client.disconnect.assert_awaited_once()
    assert coordinator._connected is False


async def test_link_lifetime_ignores_a_wall_clock_step(
    coordinator: Web888Coordinator, sleeps: list[float], clock: Clock
) -> None:
    """A five-minute clock step must not turn a 20 s link into a stable one."""
    await coordinator._async_update_data()
    await _drop_after(coordinator, clock, lived=20)
    assert coordinator._consecutive_failures == 1
    # The wall clock reads five minutes behind at connect and is corrected
    # afterwards. Measured on the wall clock the link would have "lived" 320 s.
    with patch("custom_components.web888.coordinator.time.time", return_value=clock.now - 300):
        await coordinator._async_update_data()
    await _drop_after(coordinator, clock, lived=20)
    assert coordinator._consecutive_failures == 2
