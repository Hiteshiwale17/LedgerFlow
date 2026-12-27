"""Context variables for correlation and operational log binding."""

from __future__ import annotations

from contextvars import ContextVar

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)
event_id_var: ContextVar[str | None] = ContextVar("event_id", default=None)
worker_id_var: ContextVar[str | None] = ContextVar("worker_id", default=None)
run_id_var: ContextVar[str | None] = ContextVar("run_id", default=None)
