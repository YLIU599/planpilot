import asyncio
from dataclasses import replace

from app.agents import llm_client
from app.agents.llm_client import CallBudget


class FakeClock:
    def __init__(self, start: float) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def test_per_minute_cap_refills_after_window():
    clock = FakeClock(1_800_000_000.0)
    budget = CallBudget(per_minute=2, per_day=100, clock=clock)
    assert budget.try_acquire() and budget.try_acquire()
    assert not budget.try_acquire()
    clock.now += 61
    assert budget.try_acquire()


def test_daily_cap_resets_on_next_utc_day():
    clock = FakeClock(1_800_000_000.0)
    budget = CallBudget(per_minute=100, per_day=2, clock=clock)
    assert budget.try_acquire() and budget.try_acquire()
    clock.now += 120
    assert not budget.try_acquire()
    clock.now += 86_400
    assert budget.try_acquire()


def test_exhausted_budget_skips_the_model(monkeypatch):
    calls = []

    async def fake_completion(**kwargs):
        calls.append(kwargs)
        return {"choices": [{"message": {"content": "{}"}}]}

    monkeypatch.setattr(llm_client, "acompletion", fake_completion)
    monkeypatch.setattr(llm_client, "settings", replace(llm_client.settings, enable_llm_parsing=True))
    monkeypatch.setattr(llm_client, "budget", CallBudget(per_minute=0, per_day=0))
    assert asyncio.run(llm_client.complete_json("s", "u")) is None
    assert calls == []

    monkeypatch.setattr(llm_client, "budget", CallBudget(per_minute=1, per_day=1))
    assert asyncio.run(llm_client.complete_json("s", "u")) == {}
    assert len(calls) == 1
