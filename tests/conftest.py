"""Shared fixtures for web888 tests."""
from __future__ import annotations

import asyncio

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration from custom_components/."""
    return


class FakeWebSocket:
    """Scripted stand-in for a websockets client connection.

    `script` is a list of (delay_seconds, message) pairs served by recv().
    When the script is exhausted, recv() blocks until the socket is closed.
    """

    def __init__(self, script: list[tuple[float, bytes | str]]) -> None:
        self._script = list(script)
        self.sent: list[str] = []
        self.closed = False
        self._closed_event = asyncio.Event()

    async def send(self, message: str) -> None:
        if self.closed:
            raise ConnectionError("socket is closed")
        self.sent.append(message)

    async def recv(self) -> bytes | str:
        if self._script:
            delay, message = self._script[0]
            if delay:
                # A cancelled wait (a timeout in the caller) must not lose the
                # message: it stays queued, with its delay, for the next reader.
                await asyncio.sleep(delay)
            self._script.pop(0)
            return message
        await self._closed_event.wait()
        raise ConnectionError("socket is closed")

    async def close(self) -> None:
        self.closed = True
        self._closed_event.set()

    def __aiter__(self) -> FakeWebSocket:
        return self

    async def __anext__(self) -> bytes | str:
        try:
            return await self.recv()
        except ConnectionError:
            raise StopAsyncIteration from None
