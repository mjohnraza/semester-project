"""FastAPI authentication and OAuth 2.0 scope authorization dependencies."""
from typing import Callable, Optional
import jwt
from fastapi import Depends, Header, HTTPException, status

from src.auth.auth0_verifier import auth0_verifier
from src.auth.oauth_server import OAuthError, oauth_store
from src.config import settings
from src.models.auth import AuthenticatedUser


def _verify_any_bearer_token(token: str) -> AuthenticatedUser:
    """Verify either an Auth0 RS256 token (when configured) or a local HS256 JWT."""
    if auth0_verifier.is_configured:
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") == "RS256":
                return auth0_verifier.verify_token(token)
        except jwt.PyJWTError:
            pass
    return oauth_store.verify_access_token(token)


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header must use Bearer scheme",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return parts[1].strip()


async def get_current_user(
    authorization: Optional[str] = Header(default=None),
) -> AuthenticatedUser:
    """Strictly require a valid, unrevoked OAuth 2.0 Bearer access token."""
    token = _extract_bearer_token(authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing OAuth 2.0 Bearer access token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return _verify_any_bearer_token(token)
    except OAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=exc.description,
            headers={"WWW-Authenticate": f'Bearer error="{exc.error}"'},
        ) from exc


async def get_optional_user(
    authorization: Optional[str] = Header(default=None),
) -> Optional[AuthenticatedUser]:
    """Validate Bearer token when supplied, or enforce auth when AUTH_ENFORCE_ALL=true."""
    token = _extract_bearer_token(authorization)
    if not token:
        if settings.auth_enforce_all:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return None

    try:
        return _verify_any_bearer_token(token)
    except OAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=exc.description,
            headers={"WWW-Authenticate": f'Bearer error="{exc.error}"'},
        ) from exc


def require_scopes(*required_scopes: str, optional_when_anonymous: bool = False) -> Callable:
    """Build a FastAPI dependency enforcing OAuth 2.0 scopes (401 unauthenticated, 403 insufficient scope)."""

    async def _dependency(
        user: Optional[AuthenticatedUser] = Depends(
            get_optional_user if optional_when_anonymous else get_current_user
        ),
    ) -> Optional[AuthenticatedUser]:
        if user is None:
            return None

        missing = [s for s in required_scopes if s not in user.scopes]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "insufficient_scope",
                    "message": f"Missing required OAuth 2.0 scope(s): {', '.join(missing)}",
                    "required_scopes": list(required_scopes),
                    "granted_scopes": user.scopes,
                    "role": user.role.value,
                },
            )
        return user

    return _dependency
