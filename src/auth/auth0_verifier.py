"""Auth0 RS256 JWT verification using JWKS discovery."""
import logging
from typing import Any, Dict, List, Optional
import jwt
from jwt import PyJWKClient

from src.auth.oauth_server import OAuthError, oauth_store
from src.config import settings
from src.models.auth import ROLE_SCOPES, AuthenticatedUser, UserRole

logger = logging.getLogger(__name__)


class Auth0TokenVerifier:
    """Verifies Auth0-issued RS256 access tokens against the tenant JWKS endpoint."""

    def __init__(self) -> None:
        self._jwks_client: Optional[PyJWKClient] = None
        self._jwks_domain: Optional[str] = None

    def _get_jwks_client(self, domain: str) -> PyJWKClient:
        if self._jwks_client is None or self._jwks_domain != domain:
            jwks_url = f"https://{domain}/.well-known/jwks.json"
            self._jwks_client = PyJWKClient(jwks_url, cache_keys=True)
            self._jwks_domain = domain
        return self._jwks_client

    @property
    def is_configured(self) -> bool:
        return bool(settings.auth0_domain and settings.auth0_client_id)

    def verify_token(self, token: str) -> AuthenticatedUser:
        domain = settings.auth0_domain
        if not domain:
            raise OAuthError("invalid_token", "Auth0 is not configured on this server", 401)

        try:
            jwks_client = self._get_jwks_client(domain)
            signing_key = jwks_client.get_signing_key_from_jwt(token)

            audiences: List[str] = []
            if settings.auth0_audience:
                audiences.append(settings.auth0_audience)
            if settings.auth0_client_id:
                audiences.append(settings.auth0_client_id)

            decode_kwargs: Dict[str, Any] = {
                "algorithms": ["RS256"],
                "issuer": f"https://{domain}/",
            }
            if audiences:
                decode_kwargs["audience"] = audiences
            else:
                decode_kwargs["options"] = {"verify_aud": False}

            payload = jwt.decode(token, signing_key.key, leeway=60, **decode_kwargs)
        except jwt.ExpiredSignatureError as exc:
            logger.warning("Auth0 token expired: %s", exc)
            raise OAuthError("invalid_token", "Auth0 token has expired", 401) from exc
        except jwt.PyJWTError as exc:
            logger.warning("Auth0 token validation failed: %s", exc)
            raise OAuthError("invalid_token", f"Invalid Auth0 token: {exc}", 401) from exc

        sub = str(payload.get("sub", ""))
        email = str(payload.get("email") or payload.get(f"https://{domain}/email") or f"{sub}@auth0.user")
        name = str(payload.get("name") or payload.get("nickname") or email.split("@")[0])
        provider = "google" if sub.startswith("google-oauth2|") else "auth0"

        user_rec = oauth_store.get_or_provision_external_user(
            email=email,
            name=name,
            provider=provider,
            email_verified=bool(payload.get("email_verified", True)),
        )

        # Combine Auth0 permissions/scopes with the user's assigned RBAC role scopes
        token_scopes = set(str(payload.get("scope", "")).split())
        token_perms = set(payload.get("permissions") or [])
        role_scopes = set(ROLE_SCOPES.get(user_rec.role, []))
        effective_scopes = sorted(role_scopes | token_scopes | token_perms)

        return AuthenticatedUser(
            user_id=user_rec.id,
            email=user_rec.email,
            name=user_rec.name,
            role=user_rec.role,
            scopes=effective_scopes,
            provider=provider,
            token_jti=str(payload.get("jti") or sub),
            issued_at=int(payload.get("iat", 0)),
            expires_at=int(payload.get("exp", 0)),
        )


auth0_verifier = Auth0TokenVerifier()
