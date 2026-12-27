"""FastAPI dependency injection helpers including constant-time ADMIN_KEY check."""

from __future__ import annotations

import hmac

from fastapi import Depends, Header, HTTPException, Request, status

from ledgerflow.container import Container


def get_container(request: Request) -> Container:
    return request.app.state.container  # type: ignore[no-any-return]


def require_admin_key(
    container: Container = Depends(get_container),
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
) -> None:
    """Enforce X-Admin-Key header on write/simulator endpoints when ADMIN_KEY is configured."""
    expected = container.settings.admin_key
    if not expected:
        return  # Open in local dev when ADMIN_KEY is empty
    if not x_admin_key or not hmac.compare_digest(x_admin_key, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Valid X-Admin-Key header required for write operations",
        )
