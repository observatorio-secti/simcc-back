import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from simcc.core.dependencies import get_settings
from simcc.core.settings import Settings


def require_internal_api_key(
    api_key: Annotated[str | None, Header(alias='X-Internal-API-Key')] = None,
    settings: Settings = Depends(get_settings),
) -> None:
    if not settings.INTERNAL_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail='Internal API key is not configured',
        )
    if not api_key or not secrets.compare_digest(
        api_key.encode(), settings.INTERNAL_API_KEY.encode()
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail='Invalid internal API key',
        )
