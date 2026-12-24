"""Request-local provider limits and cancellation, shared by API and SDK transports."""
from __future__ import annotations

import time
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event, RLock
from typing import Any

from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError


class RequestBudget:
    def __init__(self, seconds: float = 120, max_calls: int = 200, *, cancelled: Event | None = None,
                 response_reserve_sec: float = 0, readonly: bool = False,
                 parent: RequestBudget | None = None, synchronous_sql: bool = False) -> None:
        upper = 300 if readonly else 1800 if synchronous_sql else 180
        if (type(seconds) not in {int, float} or not 0 < seconds <= upper
                or type(max_calls) is not int or not 1 <= max_calls <= 1000):
            raise InputContractError(f"budget_sec must be in (0, {upper}]; max_provider_calls in [1, 1000]")
        self.started = time.monotonic()
        self.readonly, self.parent = readonly, parent
        self.deadline = self.started + seconds - response_reserve_sec
        self.response_reserve_sec = response_reserve_sec
        self._lock = RLock()
        self._expired = False
        self.read_progress: dict[str, Any] = {}
        self.seconds = seconds
        self.max_calls = max_calls
        self.calls = 0
        self.reads = 0
        self.effects = 0
        self.phase = "admission"
        self.cancelled = cancelled or Event()
        self.sdk_targets: dict[tuple[str, str], Any] = parent.sdk_targets if parent else {}

    def check(self) -> float:
        now = time.monotonic()
        # An absolute deadline can round up. Honor both elapsed time and any shorter deadline.
        remaining = min(self.deadline - now, self.seconds - self.response_reserve_sec - (now - self.started))
        code = "operation_cancelled" if self.cancelled.is_set() else (
            "read_budget_exhausted" if self.readonly else "operation_budget_exhausted")
        if self.cancelled.is_set() or self._expired or remaining <= 0:
            raise DataLensApiError("Operation budget or cancellation barrier reached; no further dispatch is admitted", remote_code=code,
                                   dispatch_state="not_dispatched", stage=self.phase)
        return min(remaining, self.parent.check()) if self.parent else remaining

    def dispatch(self, *, readonly: bool) -> float:
        # Expiry and admission are atomic: a timeout response cannot race a
        # new admission and incorrectly report that no effect was admitted.
        with self._lock:
            remaining = self.check()
            if self.calls >= self.max_calls:
                raise DataLensApiError("Operation provider-call limit reached", remote_code="operation_budget_exhausted",
                                       dispatch_state="not_dispatched", stage=self.phase)
            if self.parent is not None:
                remaining = min(remaining, self.parent.dispatch(readonly=readonly))
            self.calls += 1
            self.reads += int(readonly)
            self.effects += int(not readonly)
            return remaining

    def expire(self) -> dict[str, Any]:
        with self._lock:
            self._expired = True
            return self.progress()

    def progress(self) -> dict[str, Any]:
        with self._lock:
            return {"phase": self.phase, "elapsed_sec": round(time.monotonic() - self.started, 3),
                    "budget_sec": self.seconds, "response_reserve_sec": self.response_reserve_sec,
                    "max_provider_calls": self.max_calls,
                    "provider_calls": self.calls, "provider_reads": self.reads, "provider_effects": self.effects,
                    "cancel_requested": self.cancelled.is_set(), **self.read_progress}


current_budget: ContextVar[RequestBudget | None] = ContextVar("datalens_request_budget", default=None)
request_cancellation: ContextVar[Event | None] = ContextVar("datalens_request_cancellation", default=None)


@contextmanager
def operation_budget(seconds: float = 120, max_calls: int = 200, *, response_reserve_sec: float = 0,
                     synchronous_sql: bool = False):
    existing = current_budget.get()
    if existing is not None:
        yield existing
        return
    budget = RequestBudget(seconds, max_calls, cancelled=request_cancellation.get(), synchronous_sql=synchronous_sql,
                           response_reserve_sec=response_reserve_sec)
    token = current_budget.set(budget)
    try:
        yield budget
    finally:
        current_budget.reset(token)


def check_dispatch(*, readonly: bool) -> float | None:
    cancellation = request_cancellation.get()
    if cancellation is not None and cancellation.is_set():
        raise DataLensApiError("Request cancelled before provider dispatch", remote_code="operation_cancelled",
                               dispatch_state="not_dispatched")
    budget = current_budget.get()
    return budget.dispatch(readonly=readonly) if budget is not None else None


@contextmanager
def read_budget(seconds: float, *, response_reserve_sec: float = 0):
    """Bound one logical read, retaining any enclosing operation deadline/counters."""
    parent = current_budget.get()
    if parent is not None and parent.readonly:
        yield parent
        return
    budget = RequestBudget(seconds, 1000, readonly=True, parent=parent,
                           cancelled=request_cancellation.get(), response_reserve_sec=response_reserve_sec)
    token = current_budget.set(budget)
    try:
        budget.check()
        yield budget
        try:
            budget.check()
        except DataLensApiError as exc:
            if budget.calls:
                exc.dispatch_state, exc.response_received, exc.stage = "dispatched", True, "response_read"
            raise
    finally:
        current_budget.reset(token)
