"""Tests for the Web-888 WebSocket client connection handling."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.web888 import web888_client
from custom_components.web888.web888_client import Web888Client

from .conftest import FakeWebSocket

# What the device sends to an admin connection, in order (payloads shortened)
CONFIG_MESSAGES = [
    b"MSG chan_no_pwd=0",
    b"MSG chan_no_pwd_true=0",
    b"MSG max_camp=4",
    b"MSG version_maj=1 version_min=2 platform=3 ext_clk=0",
    b"MSG load_cfg=%7B%7D",
    b"MSG load_dxcfg=%7B%7D",
    b"MSG load_adm=%7B%7D",
    b"ADM admin_sdr_mode=1",
    b"ADM init=4",
]


def _script(*messages: bytes, delay: float = 0.0) -> list[tuple[float, bytes]]:
    return [(delay, m) for m in messages]


@pytest.fixture
def client() -> Web888Client:
    c = Web888Client("192.0.2.10", 8073, mode="websocket", password="pw", poll_interval=30)
    # No device behind these tests: skip the HTTP /status fetch
    c._fetch_http_status = AsyncMock(return_value=True)
    return c


async def _connect(client: Web888Client, ws: FakeWebSocket) -> tuple[bool, dict]:
    captured: dict = {}

    async def fake_connect(url: str, **kwargs):
        captured.update(kwargs, url=url)
        return ws

    with patch("websockets.connect", fake_connect):
        ok = await client._connect_websocket()
    return ok, captured


async def test_library_pings_are_disabled(client: Web888Client) -> None:
    """The Web-888 never answers ping frames; pings killed every connection."""
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    ok, kwargs = await _connect(client, ws)
    try:
        assert ok is True
        # Must be explicit: the websockets default is ping_interval=20
        assert "ping_interval" in kwargs
        assert kwargs["ping_interval"] is None
        assert "ping_timeout" not in kwargs
    finally:
        await client.disconnect()


async def test_auth_ok_is_primary(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    ok, _ = await _connect(client, ws)
    try:
        assert ok is True
        assert client.status.connected is True
        assert client.status.admin_secondary is False
        assert ws.sent[0] == "SET auth t=admin p=pw"
    finally:
        await client.disconnect()


async def test_admin_slot_busy_connects_as_secondary(client: Web888Client) -> None:
    """badp=7 arrives after the config and later than 0.3 s; it is not a failure."""
    ws = FakeWebSocket(_script(*CONFIG_MESSAGES) + [(0.5, b"MSG badp=7")])
    ok, _ = await _connect(client, ws)
    try:
        assert ok is True
        assert client.status.connected is True
        assert client.status.admin_secondary is True
        assert ws.closed is False
    finally:
        await client.disconnect()


async def test_secondary_flag_clears_on_next_primary_connect(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(*CONFIG_MESSAGES, b"MSG badp=7"))
    assert (await _connect(client, ws))[0] is True
    assert client.status.admin_secondary is True
    await client.disconnect()

    ws2 = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    try:
        assert (await _connect(client, ws2))[0] is True
        assert client.status.admin_secondary is False
    finally:
        await client.disconnect()


@pytest.mark.parametrize("code", [1, 2, 3, 4, 5, 6])
async def test_rejected_auth_fails_and_closes(
    client: Web888Client, code: int, caplog: pytest.LogCaptureFixture
) -> None:
    ws = FakeWebSocket(_script(f"MSG badp={code}".encode(), *CONFIG_MESSAGES))
    ok, _ = await _connect(client, ws)
    assert ok is False
    assert ws.closed is True
    assert client.status.connected is False
    assert f"badp={code}" in caplog.text
    assert web888_client.BADP_REASONS[code] in caplog.text


async def test_missing_auth_reply_fails(client: Web888Client, caplog: pytest.LogCaptureFixture) -> None:
    ws = FakeWebSocket(_script(*CONFIG_MESSAGES))
    with patch.object(web888_client, "AUTH_RESPONSE_TIMEOUT", 0.05):
        ok, _ = await _connect(client, ws)
    assert ok is False
    assert ws.closed is True
    assert "Authentication response not received" in caplog.text


async def test_slow_auth_reply_is_waited_for(client: Web888Client) -> None:
    """A reply 0.6 s late used to be reported as 'not received' (0.3 s limit)."""
    ws = FakeWebSocket([(0.6, b"MSG badp=0"), *_script(*CONFIG_MESSAGES)])
    ok, _ = await _connect(client, ws)
    try:
        assert ok is True
    finally:
        await client.disconnect()


async def test_poll_loop_sends_keepalive_between_polls(client: Web888Client) -> None:
    """Keepalives go out on their own cadence, however long the poll interval is."""
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    client.poll_interval = 3600  # one poll only during this test
    with patch.object(web888_client, "WS_KEEPALIVE_INTERVAL", 0.05):
        ok, _ = await _connect(client, ws)
        assert ok is True
        await asyncio.sleep(1.5)  # first poll takes ~1 s (two 0.5 s gaps)
        sent = list(ws.sent)
        await client.disconnect()

    assert sent.count("SET STATS_UPD ch=0") == 1
    assert sent.count("SET GET_USERS") == 1
    # one before the poll, then roughly every 0.05 s for the remaining ~0.5 s
    assert sent.count("SET keepalive") >= 5
    # a keepalive precedes the first stats request on a fresh connection
    assert sent.index("SET keepalive") < sent.index("SET STATS_UPD ch=0")


async def test_poll_loop_polls_on_poll_interval(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    client.poll_interval = 1.2
    with patch.object(web888_client, "WS_KEEPALIVE_INTERVAL", 0.05):
        ok, _ = await _connect(client, ws)
        assert ok is True
        await asyncio.sleep(3.0)
        sent = list(ws.sent)
        await client.disconnect()

    # polls start at ~0, ~1.2 and ~2.4 s
    assert sent.count("SET STATS_UPD ch=0") == 3


async def test_unreadable_auth_reply_is_rejected(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=x", *CONFIG_MESSAGES))
    ok, _ = await _connect(client, ws)
    assert ok is False
    assert ws.closed is True


async def test_secondary_reply_after_cfg_loaded(client: Web888Client) -> None:
    """The order a real device uses: the config ends before badp=7 arrives."""
    ws = FakeWebSocket(
        _script(*CONFIG_MESSAGES, b"MSG cfg_loaded", b"MSG rx_chans=12", b"MSG badp=7")
    )
    ok, _ = await _connect(client, ws)
    try:
        assert ok is True
        assert client.status.admin_secondary is True
    finally:
        await client.disconnect()


async def test_rejection_is_not_delayed_by_a_slow_close(client: Web888Client) -> None:
    """A peer that never completes the close must not turn a rejection into a timeout."""
    ws = FakeWebSocket(_script(b"MSG badp=1", *CONFIG_MESSAGES))

    async def hanging_close() -> None:
        await asyncio.sleep(3600)

    ws.close = hanging_close
    with patch.object(web888_client, "WS_REJECT_CLOSE_TIMEOUT", 0.05):
        ok, _ = await asyncio.wait_for(_connect(client, ws), timeout=2)
    assert ok is False


async def test_keepalive_echo_is_liveness_not_data(client: Web888Client) -> None:
    updates: list[float] = []
    client.on_update = lambda status: updates.append(status.last_update)
    ws = FakeWebSocket(
        _script(b"MSG badp=0", *CONFIG_MESSAGES)
        # 0.5 s of silence first, so connect() finishes reading its own replies
        + [(0.5, b"MSG keepalive"), (0.1, b"MSG keepalive")]
    )
    ok, _ = await _connect(client, ws)
    try:
        assert ok is True
        before = client.last_message_time
        await asyncio.sleep(1.0)
        assert updates == []  # echoes are not status updates
        assert client.status.last_update == 0.0
        assert client.last_message_time > before  # but they prove the link is alive
    finally:
        await client.disconnect()


async def test_callback_error_does_not_end_the_receive_loop(client: Web888Client) -> None:
    calls: list[int] = []

    def boom(_status) -> None:
        calls.append(1)
        raise RuntimeError("sensor bug")

    client.on_update = boom
    ws = FakeWebSocket(
        _script(b"MSG badp=0", *CONFIG_MESSAGES)
        + [(0.5, b"MSG stats_cb=%7B%7D"), (0.1, b"MSG stats_cb=%7B%7D")]
    )
    ok, _ = await _connect(client, ws)
    try:
        assert ok is True
        await asyncio.sleep(1.0)
        assert len(calls) == 2
        assert client.status.connected is True
    finally:
        await client.disconnect()


async def test_socket_closed_by_device_marks_disconnected(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))

    async def idle_poll_loop() -> None:
        await asyncio.sleep(3600)

    # only the receive loop can notice the close in this test
    client._ws_poll_loop = idle_poll_loop
    ok, _ = await _connect(client, ws)
    assert ok is True
    await ws.close()  # the device goes away; the iterator just ends
    await asyncio.sleep(0.05)
    assert client.status.connected is False
    await client.disconnect()


async def test_send_failure_marks_disconnected(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    client.poll_interval = 3600
    with patch.object(web888_client, "WS_KEEPALIVE_INTERVAL", 0.05):
        ok, _ = await _connect(client, ws)
        assert ok is True
        await asyncio.sleep(1.2)  # let the first poll finish
        ws.closed = True  # sends now fail, receive side stays silent
        await asyncio.sleep(0.3)
    assert client.status.connected is False
    await client.disconnect()


async def test_disconnect_stops_tasks_and_closes_everything(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    ok, _ = await _connect(client, ws)
    assert ok is True
    session = await client._get_http_session()
    receive_task, poll_task = client._ws_task, client._poll_task

    await client.disconnect()

    assert receive_task.done() and poll_task.done()
    assert ws.closed is True
    assert session.closed is True
    assert client.status.connected is False


async def test_http_status_failure_does_not_drop_a_websocket_connection(
    client: Web888Client,
) -> None:
    """/status is extra data in WebSocket mode; the socket decides the state."""
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    ok, _ = await _connect(client, ws)
    try:
        assert ok is True
        with patch.object(client, "_get_http_session", side_effect=OSError("no route")):
            assert await Web888Client.fetch_http_status(client) is False
        assert client.status.connected is True
    finally:
        await client.disconnect()


async def test_http_mode_reports_failure_and_never_opens_a_websocket() -> None:
    http_client = Web888Client("192.0.2.10", 8073, mode="http")

    def no_websocket(*_args, **_kwargs):
        raise AssertionError("HTTP mode must not open a WebSocket")

    with (
        patch("websockets.connect", no_websocket),
        patch.object(http_client, "_get_http_session", side_effect=OSError("no route")),
    ):
        assert await http_client.connect() is False
    assert http_client.status.connected is False


async def test_next_poll_is_not_delayed_by_the_keepalive_sleep(client: Web888Client) -> None:
    """When a poll is due sooner than the keepalive interval, sleep only until the poll."""
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    client.poll_interval = 1.2
    with patch.object(web888_client, "WS_KEEPALIVE_INTERVAL", 0.8):
        ok, _ = await _connect(client, ws)
        assert ok is True
        await asyncio.sleep(2.9)
        sent = list(ws.sent)
        await client.disconnect()

    # polls at ~0, ~1.2 and ~2.4 s; sleeping a full 0.8 s each time gives only two
    assert sent.count("SET STATS_UPD ch=0") == 3


async def test_public_connect_uses_the_websocket_path(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))

    async def fake_connect(_url: str, **_kwargs):
        return ws

    with patch("websockets.connect", fake_connect):
        assert await client.connect() is True
    assert client.status.connected is True
    await client.disconnect()


async def test_connect_does_not_wait_for_a_slow_status_fetch(client: Web888Client) -> None:
    """The extra /status fetch at connect is bounded, so connect stays inside 10 s."""

    async def slow_fetch() -> bool:
        await asyncio.sleep(3600)
        return True

    client._fetch_http_status = slow_fetch
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    with patch.object(web888_client, "CONNECT_HTTP_TIMEOUT", 0.05):
        ok, _ = await asyncio.wait_for(_connect(client, ws), timeout=3)
    assert ok is True
    client._fetch_http_status = AsyncMock(return_value=True)
    await client.disconnect()


def test_stats_parsing_reads_sequence_errors_not_bandwidth(client: Web888Client) -> None:
    """'as' is total bandwidth in kB/s; the sequence error count is 'ae'."""
    stats = '{"ct":100,"ac":20,"wc":40,"ah":10,"as":70,"ad":1,"au":2,"ae":3,"ar":4}'
    client._parse_ws_message(f"MSG stats_cb={stats}".encode())

    assert client.status.system.sequence_errors == 3
    assert client.status.system.realtime_errors == 4
    assert client.status.system.dropped == 1
    assert client.status.system.underruns == 2


async def test_configured_password_is_what_gets_sent() -> None:
    other = Web888Client("192.0.2.10", 8073, mode="websocket", password="s3cret-2")
    other._fetch_http_status = AsyncMock(return_value=True)
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    ok, _ = await _connect(other, ws)
    try:
        assert ok is True
        assert ws.sent[0] == "SET auth t=admin p=s3cret-2"
    finally:
        await other.disconnect()


async def test_long_config_before_secondary_reply(client: Web888Client) -> None:
    """The auth wait is bounded by time, not by how many messages precede the reply."""
    many = [f"MSG extra_{i}=1".encode() for i in range(60)]
    ws = FakeWebSocket(_script(*CONFIG_MESSAGES, *many, b"MSG badp=7"))
    ok, _ = await _connect(client, ws)
    try:
        assert ok is True
        assert client.status.admin_secondary is True
    finally:
        await client.disconnect()


async def test_slow_config_stream_stops_at_the_drain_limit(client: Web888Client) -> None:
    """Messages that each arrive in time must not add up past the overall limit."""
    slow = [(0.1, f"MSG extra_{i}=1".encode()) for i in range(40)]  # 4 s in all
    ws = FakeWebSocket(_script(b"MSG badp=0") + slow)
    loop = asyncio.get_running_loop()
    with (
        patch.object(web888_client, "CONFIG_DRAIN_TIMEOUT", 0.5),
        patch.object(web888_client, "CONFIG_MESSAGE_TIMEOUT", 0.05),
    ):
        started = loop.time()
        ok, _ = await _connect(client, ws)
        took = loop.time() - started
    try:
        assert ok is True
        assert took < 1.5  # 0.5 s of draining, then one short wait for config_cb
    finally:
        await client.disconnect()


async def test_connect_stays_inside_its_budget(client: Web888Client) -> None:
    """Slow stages share one budget; optional ones are skipped when it runs out."""

    async def slow_fetch() -> bool:
        await asyncio.sleep(3600)
        return True

    client._fetch_http_status = slow_fetch
    slow = [(0.25, m) for m in CONFIG_MESSAGES]
    ws = FakeWebSocket(slow + [(0.25, b"MSG badp=7")])
    with patch.object(web888_client, "CONNECT_BUDGET", 3.0):
        started = asyncio.get_running_loop().time()
        ok, _ = await _connect(client, ws)
        took = asyncio.get_running_loop().time() - started
    assert ok is True
    assert took < 3.5
    client._fetch_http_status = AsyncMock(return_value=True)
    await client.disconnect()


async def test_silent_link_is_dropped_once_echoes_were_seen(client: Web888Client) -> None:
    """A device that vanishes without closing the socket is noticed by the silence."""
    # echoes arrive for about 2 s after the connect, then the device goes silent
    echoes = [(0.5, b"MSG keepalive")] + [(0.1, b"MSG keepalive")] * 15
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES) + echoes)
    client.poll_interval = 3600
    try:
        with (
            patch.object(web888_client, "WS_KEEPALIVE_INTERVAL", 0.05),
            patch.object(web888_client, "WS_SILENCE_LIMIT", 0.5),
        ):
            ok, _ = await _connect(client, ws)
            assert ok is True
            await asyncio.sleep(1.4)  # first poll done, echoes still flowing
            assert client._echo_seen is True
            assert client.status.connected is True
            await asyncio.sleep(2.0)  # echoes ended, silence exceeds the limit
        assert client.status.connected is False
    finally:
        await client.disconnect()


async def test_silence_is_tolerated_when_the_device_never_echoes(client: Web888Client) -> None:
    """Firmware that does not echo keepalives must not be dropped for being quiet."""
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    client.poll_interval = 3600
    with (
        patch.object(web888_client, "WS_KEEPALIVE_INTERVAL", 0.05),
        patch.object(web888_client, "WS_SILENCE_LIMIT", 0.4),
    ):
        ok, _ = await _connect(client, ws)
        assert ok is True
        await asyncio.sleep(2.0)
    assert client._echo_seen is False
    assert client.status.connected is True
    await client.disconnect()


async def test_blocked_send_marks_disconnected(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    client.poll_interval = 3600
    with (
        patch.object(web888_client, "WS_KEEPALIVE_INTERVAL", 0.05),
        patch.object(web888_client, "WS_SEND_TIMEOUT", 0.1),
    ):
        ok, _ = await _connect(client, ws)
        assert ok is True
        await asyncio.sleep(1.2)  # first poll done

        async def stuck_send(_message: str) -> None:
            await asyncio.sleep(3600)

        ws.send = stuck_send
        await asyncio.sleep(0.5)
    assert client.status.connected is False
    await client.disconnect()


async def test_disconnect_cleans_up_even_if_the_close_hangs(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    ok, _ = await _connect(client, ws)
    assert ok is True
    session = await client._get_http_session()

    async def hanging_close() -> None:
        await asyncio.sleep(3600)

    ws.close = hanging_close
    with patch.object(web888_client, "WS_REJECT_CLOSE_TIMEOUT", 0.05):
        await asyncio.wait_for(client.disconnect(), timeout=2)

    assert session.closed is True
    assert client.status.connected is False
    assert client._ws is None


async def test_http_fetch_does_not_vouch_for_the_websocket(client: Web888Client) -> None:
    """Only messages on the socket count toward how long the link has lived."""
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    ok, _ = await _connect(client, ws)
    try:
        assert ok is True
        before = client.last_message_time

        class _Resp:
            status = 200

            async def text(self) -> str:
                return "status=active\nusers=1\n"

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_exc) -> None:
                return None

        class _Sess:
            closed = False

            def get(self, _url: str):
                return _Resp()

        await asyncio.sleep(0.05)
        with patch.object(client, "_get_http_session", AsyncMock(return_value=_Sess())):
            assert await Web888Client.fetch_http_status(client) is True
        assert client.last_message_time == before
    finally:
        await client.disconnect()


async def test_http_mode_connect_starts_polling() -> None:
    http_client = Web888Client("192.0.2.10", 8073, mode="http", poll_interval=0.05)
    fetch = AsyncMock(return_value=True)
    http_client._fetch_http_status = fetch

    assert await http_client.connect() is True
    await asyncio.sleep(0.3)
    await http_client.disconnect()

    assert fetch.await_count >= 3  # the connect check, then repeated polls


def test_keepalive_interval_is_well_under_server_limit() -> None:
    # The server drops an admin connection after 60 s without a keepalive.
    # A poll can add about 11 s (1 s of pacing plus a 10 s HTTP timeout).
    assert web888_client.WS_KEEPALIVE_INTERVAL + 1 + web888_client.HTTP_TIMEOUT < 30


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("MSG badp=0", 0),
        ("MSG badp=7", 7),
        ("MSG badp=1 foo=2", 1),
        ("MSG badp=", None),
        ("MSG badp=x", None),
    ],
)
def test_parse_badp(text: str, expected: int | None) -> None:
    assert web888_client._parse_badp(text) == expected


# ---------- v1.2.4 ----------


async def test_first_status_callback_already_says_connected(client: Web888Client) -> None:
    """The Docker bridge publishes whatever on_update is given."""
    seen: list[bool] = []

    async def fetch_and_notify() -> bool:
        # what fetch_http_status does on a 200 reply in WebSocket mode
        seen.append(client.status.connected)
        return True

    client._fetch_http_status = fetch_and_notify
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    ok, _ = await _connect(client, ws)
    try:
        assert ok is True
        assert seen == [True]
    finally:
        client._fetch_http_status = AsyncMock(return_value=True)
        await client.disconnect()


async def test_failed_connect_closes_the_socket_it_opened(client: Web888Client) -> None:
    """An error after the socket is open must not leave it behind."""
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))

    async def broken_fetch() -> bool:
        raise RuntimeError("unexpected")

    client._fetch_http_status = broken_fetch
    ok, _ = await _connect(client, ws)
    assert ok is False
    assert ws.closed is True
    assert client._ws is None
    assert client.status.connected is False


@pytest.mark.parametrize("code", [1, 5])
async def test_rejected_login_leaves_no_socket_reference(client: Web888Client, code: int) -> None:
    ws = FakeWebSocket(_script(f"MSG badp={code}".encode(), *CONFIG_MESSAGES))
    ok, _ = await _connect(client, ws)
    assert ok is False
    assert client._ws is None


async def test_liveness_ignores_a_wall_clock_step(client: Web888Client) -> None:
    """A clock step (NTP) must not make a quiet link look alive, or a live one dead."""
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    with patch.object(web888_client.time, "time", return_value=4_000_000_000.0):
        ok, _ = await _connect(client, ws)
        try:
            assert ok is True
            assert client.last_message_time < 1_000_000_000.0  # monotonic, not wall clock
            assert abs(web888_client.time.monotonic() - client.last_message_time) < 5
        finally:
            await client.disconnect()


async def test_cancelled_connect_is_not_left_marked_connected(client: Web888Client) -> None:
    """A caller's timeout cancels the connect while the status fetch is running."""

    async def slow_fetch() -> bool:
        await asyncio.sleep(3600)
        return True

    client._fetch_http_status = slow_fetch
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))

    async def fake_connect(_url: str, **_kwargs):
        return ws

    with patch("websockets.connect", fake_connect), patch.object(web888_client, "CONNECT_HTTP_TIMEOUT", 60):
        task = asyncio.create_task(client._connect_websocket())
        for _ in range(200):
            await asyncio.sleep(0.01)
            if client.status.connected:
                break
        assert client.status.connected is True  # login done, status fetch in flight
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert client.status.connected is False
    assert ws.closed is True
    assert client._ws is None
    assert client._ws_task is None and client._poll_task is None


async def test_disconnect_during_the_status_fetch_starts_no_loops(
    client: Web888Client, caplog: pytest.LogCaptureFixture
) -> None:
    """The entry is unloaded while a connect is in flight."""

    async def fetch_while_unloading() -> bool:
        await client.disconnect()
        return False

    client._fetch_http_status = fetch_while_unloading
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    ok, _ = await _connect(client, ws)
    assert ok is False
    assert client.status.connected is False
    assert client._running is False
    assert client._ws_task is None and client._poll_task is None
    assert "ERROR" not in caplog.text


async def test_closing_twice_closes_the_socket_once(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    closes = 0
    real_close = ws.close

    async def counting_close() -> None:
        nonlocal closes
        closes += 1
        await asyncio.sleep(0)
        await real_close()

    ws.close = counting_close
    client._ws = ws
    await asyncio.gather(client._close_ws_quietly(), client._close_ws_quietly())
    assert closes == 1
    assert client._ws is None


async def test_http_mode_liveness_is_on_the_monotonic_clock() -> None:
    """The coordinator subtracts a monotonic connect time from this value."""
    http_client = Web888Client("192.0.2.10", 8073, mode="http")
    response = AsyncMock()
    response.status = 200
    response.text = AsyncMock(return_value="status=active\nname=Test\n")
    context = AsyncMock()
    context.__aenter__.return_value = response
    session = AsyncMock()
    session.get = lambda _url: context
    http_client._get_http_session = AsyncMock(return_value=session)
    with patch.object(web888_client.time, "time", return_value=4_000_000_000.0):
        await http_client.fetch_http_status()
    assert http_client.status.last_update == 4_000_000_000.0  # shown to the user: wall clock
    assert http_client.last_message_time < 1_000_000_000.0  # used for intervals: monotonic
    assert abs(web888_client.time.monotonic() - http_client.last_message_time) < 5


async def test_received_messages_keep_liveness_on_the_monotonic_clock(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES, b"MSG keepalive"))
    with patch.object(web888_client.time, "time", return_value=4_000_000_000.0):
        ok, _ = await _connect(client, ws)
        try:
            assert ok is True
            await asyncio.sleep(0.05)  # let the receive loop take the echo
            assert client.last_message_time < 1_000_000_000.0
        finally:
            await client.disconnect()


async def test_failure_before_the_socket_opens_is_still_logged_as_an_error(
    client: Web888Client, caplog: pytest.LogCaptureFixture
) -> None:
    """A refused or unreachable receiver is a failure, not a quiet shutdown."""

    async def refused(_url: str, **_kwargs):
        raise ConnectionRefusedError("refused")

    with patch("websockets.connect", refused):
        ok = await client._connect_websocket()
    assert ok is False
    assert "WebSocket connection failed" in caplog.text
    assert "ERROR" in caplog.text


async def test_connect_cancelled_before_login_closes_the_socket(client: Web888Client) -> None:
    """Cancelled while still waiting for the login reply: nothing was marked connected yet."""
    ws = FakeWebSocket(_script(b"MSG badp=0", delay=3600))

    async def fake_connect(_url: str, **_kwargs):
        return ws

    with patch("websockets.connect", fake_connect):
        task = asyncio.create_task(client._connect_websocket())
        for _ in range(50):
            await asyncio.sleep(0.01)
            if client._ws is ws:
                break
        assert client.status.connected is False
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert ws.closed is True
    assert client._ws is None


class _Transport:
    def __init__(self) -> None:
        self.aborted = False

    def is_closing(self) -> bool:
        return self.aborted

    def abort(self) -> None:
        self.aborted = True


async def test_socket_is_torn_down_when_the_polite_close_hangs(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    ws.transport = _Transport()

    async def hanging_close() -> None:
        await asyncio.sleep(3600)

    ws.close = hanging_close
    client._ws = ws
    await asyncio.wait_for(client._close_ws_quietly(0.05), timeout=3)
    assert ws.transport.aborted is True
    assert client._ws is None


async def test_socket_is_torn_down_when_the_close_is_itself_cancelled(client: Web888Client) -> None:
    ws = FakeWebSocket(_script(b"MSG badp=0", *CONFIG_MESSAGES))
    ws.transport = _Transport()

    async def hanging_close() -> None:
        await asyncio.sleep(3600)

    ws.close = hanging_close
    client._ws = ws
    task = asyncio.create_task(client._close_ws_quietly(60))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ws.transport.aborted is True
