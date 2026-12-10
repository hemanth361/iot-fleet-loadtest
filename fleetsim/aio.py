"""Event-loop helper: paho/aiomqtt need add_reader(), which the Windows Proactor loop lacks."""

from __future__ import annotations

import asyncio
import select
import selectors
import sys
from collections.abc import Coroutine
from typing import Any, TypeVar

T = TypeVar("T")

WSAENOTSOCK = 10038


class _TolerantSelectSelector(selectors.SelectSelector):
    """Windows only: when a peer closes a socket that is still registered, select() fails the whole
    batch with WSAENOTSOCK. Drop the dead handles and carry on instead of crashing the run."""

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        try:
            return super().select(timeout)
        except OSError as exc:
            if getattr(exc, "winerror", None) != WSAENOTSOCK:
                raise
            for key in list(self.get_map().values()):
                try:
                    select.select([key.fd], [], [], 0)
                except OSError:
                    self.unregister(key.fileobj)
            return []


def new_loop() -> asyncio.AbstractEventLoop:
    if sys.platform == "win32":
        return asyncio.SelectorEventLoop(_TolerantSelectSelector())
    return asyncio.new_event_loop()


def run(coro: Coroutine[Any, Any, T]) -> T:
    loop = new_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()
