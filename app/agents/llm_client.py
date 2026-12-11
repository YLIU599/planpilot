from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from typing import Any, Callable

from app.config import settings

try:
    from litellm import acompletion  # type: ignore
except Exception:  # pragma: no cover - fallback path for minimal local tests
    acompletion = None


class CallBudget:
    """Per-process caps on model calls: a sliding one-minute window and a UTC-day count."""

    def __init__(self, per_minute: int, per_day: int, clock: Callable[[], float] = time.time) -> None:
        self.per_minute = per_minute
        self.per_day = per_day
        self._clock = clock
        self._recent: deque[float] = deque()
        self._day: tuple[int, int, int] | None = None
        self._day_count = 0
        self._lock = threading.Lock()

    def try_acquire(self) -> bool:
        now = self._clock()
        day = time.gmtime(now)[:3]
        with self._lock:
            if day != self._day:
                self._day, self._day_count = day, 0
            while self._recent and now - self._recent[0] >= 60:
                self._recent.popleft()
            if len(self._recent) >= self.per_minute or self._day_count >= self.per_day:
                return False
            self._recent.append(now)
            self._day_count += 1
            return True


budget = CallBudget(settings.llm_calls_per_minute, settings.llm_calls_per_day)


def _extract_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except Exception:
        return None


async def complete_json(system_prompt: str, user_prompt: str, temperature: float = 0.1) -> dict[str, Any] | None:
    """Return parsed JSON from the model, or None so the caller uses the rule-based parser."""
    if not settings.enable_llm_parsing or acompletion is None:
        return None
    if not budget.try_acquire():
        return None
    extra: dict[str, Any] = {}
    if settings.model.startswith("vertex_ai/"):
        extra["vertex_location"] = settings.vertex_location
        if settings.vertex_project_id:
            extra["vertex_project"] = settings.vertex_project_id
    try:
        resp = await acompletion(
            model=settings.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=temperature,
            timeout=settings.llm_timeout_seconds,
            **extra,
        )
        content = resp["choices"][0]["message"]["content"]
        return _extract_json(content)
    except Exception:
        return None
