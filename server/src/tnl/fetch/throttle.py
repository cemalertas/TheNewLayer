"""Per-host pacing and hourly request budgets. Both take an injectable clock; neither sleeps
on its own account, except ``HostThrottle.wait`` which probes use."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable

USER_AGENT = "tnl/0.1"
HOST_SPACING_S = 3.0
_HOUR_S = 3600.0


class HostThrottle:
    """Keeps at least ``min_interval_s`` between two requests to the same host.

    ``clock`` and ``sleep`` are injectable so tests never wait. ``wait`` and ``mark`` serve
    one-at-a-time callers (the probes); ``reserve`` serves concurrent ones.
    """

    def __init__(
        self,
        min_interval_s: float = HOST_SPACING_S,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._interval = min_interval_s
        self._clock = clock
        self._sleep = sleep
        self._last: dict[str, float] = {}

    async def wait(self, host: str) -> None:
        last = self._last.get(host)
        if last is None:
            return
        delay = last + self._interval - self._clock()
        if delay > 0:
            await self._sleep(delay)

    def mark(self, host: str) -> None:
        self._last[host] = self._clock()

    def reserve(self, host: str, min_interval_s: float | None = None) -> float:
        """Book this host's next slot in one step and return how long to wait for it.

        The slot is at least ``min_interval_s`` (default: the throttle's own) after the slot
        booked before it, so requests that call this together are lined up, not released
        together. There is no await in here: two tasks never get the same slot.
        """
        interval = self._interval if min_interval_s is None else min_interval_s
        now = self._clock()
        last = self._last.get(host)
        start = now if last is None else max(now, last + interval)
        self._last[host] = start
        return start - now


class HourlyBudget:
    """At most ``per_hour`` requests to one host in any sliding hour."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._taken: dict[str, deque[float]] = {}

    def take(self, host: str, per_hour: int) -> float | None:
        """Use one slot. ``None``: allowed. Otherwise nothing is used and the number is the
        seconds until the oldest slot of the hour frees."""
        now = self._clock()
        taken = self._taken.setdefault(host, deque())
        while taken and taken[0] <= now - _HOUR_S:
            taken.popleft()
        if len(taken) < per_hour:
            taken.append(now)
            return None
        return taken[0] + _HOUR_S - now
