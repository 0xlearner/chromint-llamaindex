"""Concurrency with manners: a global cap, a per-host cap, and jittered
spacing between request starts on the same host.

    pool = HostPool(max_concurrency=8, per_host=2, interval=1.0)
    async with pool.slot("www.etsy.com"):
        ...one request...

Spacing is jittered (interval × 0.5–1.5) so parallel fetches of one site
don't arrive as a burst on a fixed beat; `backoff(host)` pushes a host's
next start out after a 429/503.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any


class HostPool:
    def __init__(
        self,
        max_concurrency: int = 8,
        per_host: int = 2,
        interval: float = 1.0,
        *,
        jitter: tuple[float, float] = (0.5, 1.5),
        rand: Callable[[float, float], float] = random.uniform,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.per_host = per_host
        self.interval = interval
        self.jitter = jitter
        self._rand = rand
        self._clock = clock
        self._global = asyncio.Semaphore(max_concurrency)
        self._hosts: dict[str, asyncio.Semaphore] = {}
        self._next_start: dict[str, float] = {}
        self._pace_lock = asyncio.Lock()

    @asynccontextmanager
    async def slot(self, host: str) -> AsyncIterator[None]:
        """Hold a request slot for `host`: waits for the host's cap, the
        global cap, and the host's next jittered start time."""
        host_sem = self._hosts.setdefault(host, asyncio.Semaphore(self.per_host))
        async with host_sem:
            await self._pace(host)
            async with self._global:
                yield

    async def _pace(self, host: str) -> None:
        async with self._pace_lock:  # reserve a start time, then sleep outside the lock
            now = self._clock()
            start = max(now, self._next_start.get(host, now))
            self._next_start[host] = start + self.interval * self._rand(*self.jitter)
        if start > now:
            await asyncio.sleep(start - now)

    def backoff(self, host: str, seconds: float = 10.0) -> None:
        """Push `host`'s next start at least `seconds` (jittered) from now."""
        until = self._clock() + seconds * self._rand(*self.jitter)
        self._next_start[host] = max(self._next_start.get(host, 0.0), until)


#: Connection failures worth another try (a burst of DNS lookups can make a
#: local resolver drop some; connects and timeouts flap).
TRANSIENT = ("dns error", "Connect", "timed out", "connection reset", "Connection reset")


def transient(exc: BaseException) -> bool:
    text = str(exc)
    return type(exc).__name__ == "TimeoutError" or any(t in text for t in TRANSIENT)


async def retrying(
    call: Callable[[], Any],
    *,
    attempts: int = 3,
    base: float = 0.5,
    rand: Callable[[float, float], float] = random.uniform,
) -> Any:
    """`await call()`, retried on transient connection errors with jittered
    exponential backoff (base × 2^n × 0.5–1.5)."""
    for attempt in range(attempts):
        try:
            return await call()
        except Exception as exc:
            if attempt == attempts - 1 or not transient(exc):
                raise
            await asyncio.sleep(base * 2**attempt * rand(0.5, 1.5))
