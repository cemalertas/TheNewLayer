from __future__ import annotations

import pytest

from tnl.fetch.throttle import USER_AGENT, HostThrottle, HourlyBudget


class FakeTime:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_user_agent_is_the_plain_product_token() -> None:
    assert USER_AGENT == "tnl/0.1"


def test_reserve_books_consecutive_slots_one_interval_apart() -> None:
    fake = FakeTime()
    throttle = HostThrottle(3.0, clock=fake.clock, sleep=fake.sleep)
    assert throttle.reserve("a.test") == 0.0
    assert throttle.reserve("a.test") == pytest.approx(3.0)
    assert throttle.reserve("a.test") == pytest.approx(6.0)  # booked behind the second


def test_reserve_keeps_hosts_apart() -> None:
    fake = FakeTime()
    throttle = HostThrottle(3.0, clock=fake.clock, sleep=fake.sleep)
    assert throttle.reserve("a.test") == 0.0
    assert throttle.reserve("b.test") == 0.0


def test_reserve_counts_time_that_already_passed() -> None:
    fake = FakeTime()
    throttle = HostThrottle(3.0, clock=fake.clock, sleep=fake.sleep)
    throttle.reserve("a.test")
    fake.now += 2.0
    assert throttle.reserve("a.test") == pytest.approx(1.0)
    fake.now += 60.0  # long after the booked slot: no wait, and no debt carried over
    assert throttle.reserve("a.test") == 0.0
    assert throttle.reserve("a.test") == pytest.approx(3.0)


def test_reserve_takes_a_spacing_for_one_host() -> None:
    fake = FakeTime()
    throttle = HostThrottle(3.0, clock=fake.clock, sleep=fake.sleep)
    throttle.reserve("a.test", 0.2)
    assert throttle.reserve("a.test", 0.2) == pytest.approx(0.2)
    # zero spacing: no extra gap, but still behind the slot booked before it
    assert throttle.reserve("a.test", 0.0) == pytest.approx(0.2)


async def test_wait_and_mark_still_work_beside_reserve() -> None:
    fake = FakeTime()
    throttle = HostThrottle(3.0, clock=fake.clock, sleep=fake.sleep)
    await throttle.wait("a.test")
    throttle.mark("a.test")
    await throttle.wait("a.test")
    assert fake.sleeps == [pytest.approx(3.0)]


def test_budget_allows_up_to_the_limit_then_reports_the_wait() -> None:
    fake = FakeTime()
    budget = HourlyBudget(clock=fake.clock)
    assert budget.take("a.test", 2) is None
    fake.now += 10
    assert budget.take("a.test", 2) is None
    fake.now += 10
    wait = budget.take("a.test", 2)
    assert wait == pytest.approx(3600 - 20)  # the oldest slot frees an hour after it was taken


def test_budget_refused_take_uses_no_slot() -> None:
    fake = FakeTime()
    budget = HourlyBudget(clock=fake.clock)
    assert budget.take("a.test", 1) is None
    first = budget.take("a.test", 1)
    second = budget.take("a.test", 1)
    assert first == second == pytest.approx(3600)


def test_budget_slots_free_after_an_hour() -> None:
    fake = FakeTime()
    budget = HourlyBudget(clock=fake.clock)
    assert budget.take("a.test", 1) is None
    fake.now += 3599
    assert budget.take("a.test", 1) == pytest.approx(1.0)
    fake.now += 1
    assert budget.take("a.test", 1) is None


def test_budget_counts_hosts_separately() -> None:
    fake = FakeTime()
    budget = HourlyBudget(clock=fake.clock)
    assert budget.take("a.test", 1) is None
    assert budget.take("b.test", 1) is None
    assert budget.take("a.test", 1) is not None
