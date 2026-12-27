"""Default event processor with cached runtime chaos rates."""

from __future__ import annotations

import random
import time
from collections.abc import Callable

from ledgerflow.application.simulator import CHAOS_SETTING_KEY
from ledgerflow.domain.errors import PermanentError, RetryableError
from ledgerflow.domain.models import Event, validate_upi_account
from ledgerflow.generator.events import BLOCKED_ACCOUNTS
from ledgerflow.ports.unit_of_work import UnitOfWork


class DefaultEventProcessor:
    """Validates payment accounts and optionally applies live chaos rates from runtime_settings."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork] | None = None,
        *,
        retryable_failure_rate: float = 0.0,
        permanent_failure_rate: float = 0.0,
        cache_ttl_seconds: float = 2.0,
        rng: random.Random | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._default_retryable = retryable_failure_rate
        self._default_permanent = permanent_failure_rate
        self._cache_ttl = cache_ttl_seconds
        self._cached_rates: tuple[float, float] = (retryable_failure_rate, permanent_failure_rate)
        self._cache_expires_at = 0.0
        self._rng = rng or random.Random()

    async def _get_chaos_rates(self) -> tuple[float, float]:
        if self._uow_factory is None:
            return self._default_retryable, self._default_permanent
        now = time.monotonic()
        if now < self._cache_expires_at:
            return self._cached_rates
        try:
            async with self._uow_factory() as uow:
                cfg = await uow.stats.get_setting(CHAOS_SETTING_KEY)
            if cfg is not None:
                r_rate = float(cfg.get("retryable_failure_rate", self._default_retryable))
                p_rate = float(cfg.get("permanent_failure_rate", self._default_permanent))
                self._cached_rates = (max(0.0, min(r_rate, 0.95)), max(0.0, min(p_rate, 0.95)))
            else:
                self._cached_rates = (self._default_retryable, self._default_permanent)
        except Exception:
            # Do not break worker processing if runtime_settings is unavailable.
            pass
        self._cache_expires_at = now + self._cache_ttl
        return self._cached_rates

    async def process(self, event: Event) -> None:
        if not validate_upi_account(event.payer_account) or not validate_upi_account(
            event.payee_account
        ):
            raise PermanentError("Invalid UPI account format")
        if event.amount_minor <= 0:
            raise PermanentError("Non-positive amount_minor")
        if event.payer_account in BLOCKED_ACCOUNTS or event.payee_account in BLOCKED_ACCOUNTS:
            raise PermanentError(f"Blocked account rejected: {event.payer_account}")

        retryable_rate, _permanent_rate = await self._get_chaos_rates()
        if retryable_rate > 0 and self._rng.random() < retryable_rate:
            raise RetryableError("Upstream bank timeout (simulated transient fault)")
