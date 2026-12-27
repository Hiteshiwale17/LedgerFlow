"""structlog JSON / console logging setup with contextvars binding."""

from __future__ import annotations

import logging
import sys
from collections.abc import MutableMapping
from typing import Any

import structlog

from ledgerflow.observability.context import (
    correlation_id_var,
    event_id_var,
    run_id_var,
    worker_id_var,
)

_REDACTED_KEYS = frozenset({"x-admin-key", "authorization", "admin_key", "password", "secret"})


def _bind_context_vars(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    for name, var in (
        ("correlation_id", correlation_id_var),
        ("event_id", event_id_var),
        ("worker_id", worker_id_var),
        ("run_id", run_id_var),
    ):
        val = var.get()
        if val is not None and name not in event_dict:
            event_dict[name] = val
    for k in list(event_dict.keys()):
        if k.lower() in _REDACTED_KEYS:
            event_dict[k] = "[REDACTED]"
    return event_dict


def configure_logging(*, level: str = "INFO", log_format: str = "json") -> None:
    """Configure structlog and stdlib root logger."""
    log_level = getattr(logging, level.upper(), logging.INFO)
    renderer: structlog.types.Processor = (
        structlog.dev.ConsoleRenderer()
        if log_format == "console"
        else structlog.processors.JSONRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _bind_context_vars,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=False,
    )
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=log_level, force=True)


def get_logger(name: str = "ledgerflow") -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)  # type: ignore[no-any-return]
