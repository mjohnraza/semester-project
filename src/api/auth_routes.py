"""FastAPI routes for OAuth 2.0 Authorization Code + PKCE, Token issuance, Revocation, and RBAC."""
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from src.auth.dependencies import get_current_user, require_scopes
from src.auth.oauth_server import OAuthError, REGISTERED_CLIENTS, oauth_store
from src.auth.rate_limit import SlidingWindowRateLimiter, client_key
from src.config import settings
from src.models.auth import (
    ROLE_SCOPES,
    SCOPE_CATALOG,
    AuthenticatedUser,
    LoginRequest,
    OAuthAuthorizeDecisionRequest,
    OAuthTokenResponse,
    RegisterRequest,
    RegisterResponse,
    ResendVerificationRequest,
    RevokeRequest,
    RoleUpdateRequest,
    UserPublic,
    VerifyEmailRequest,
)

logger = logging.getLogger(__name__)
auth_router = APIRouter(prefix="/api/auth", tags=["OAuth 2.0 & RBAC"])

# Authentication throttles (IP-wide plus per-account for credential endpoints).
_login_limiter = SlidingWindowRateLimiter(limit=10, window_seconds=60)
_login_ip_limiter = SlidingWindowRateLimiter(limit=30, window_seconds=60)
_register_limiter = SlidingWindowRateLimiter(limit=5, window_seconds=300)
_token_limiter = SlidingWindowRateLimiter(limit=30, window_seconds=60)
_verify_limiter = SlidingWindowRateLimiter(limit=10, window_seconds=300)
_resend_limiter = SlidingWindowRateLimiter(limit=3, window_seconds=900)

_GENERIC_REGISTER_MESSAGE = (
    "If this email address can be registered, a verification code has been sent."
)
_GENERIC_RESEND_MESSAGE = (
    "If an unverified account exists for this address, a new verification code has been sent."
)


@auth_router.get("/.well-known/openid-configuration")
async def openid_configuration(request: Request):
    """OAuth 2.0 / OIDC Discovery document advertising server endpoints and PKCE support."""
    base = str(request.base_url).rstrip("/")
    return {
        "issuer": settings.auth_issuer,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/api/auth/oauth/token",
        "userinfo_endpoint": f"{base}/api/auth/oauth/userinfo",
        "revocation_endpoint": f"{base}/api/auth/oauth/revoke",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token", "password"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": list(SCOPE_CATALOG.keys()),
        "claims_supported": ["sub", "email", "name", "role", "scope", "provider", "iss", "aud", "exp", "iat", "jti"],
    }


@auth_router.get("/auth0/config")
async def get_auth0_public_config():
    """Return non-secret Auth0 SPA configuration loaded from environment."""
    configured = bool(settings.auth0_domain and settings.auth0_client_id)
    return {
        "configured": configured,
        "domain": settings.auth0_domain or "",
        "clientId": settings.auth0_client_id or "",
        "audience": settings.auth0_audience or "",
    }


@auth_router.get("/oauth/providers")
async def list_oauth_providers():
    """Return available OAuth 2.0 identity providers and their configuration status."""
    google_ready = bool(settings.google_oauth_client_id and settings.google_oauth_client_secret)
    github_ready = bool(settings.github_oauth_client_id and settings.github_oauth_client_secret)
    return {
        "providers": [
            {
                "id": "local",
                "name": "Editorial Identity Provider (OAuth 2.0 + PKCE)",
                "configured": True,
                "supports_pkce": True,
                "authorize_path": "/oauth/authorize",
                "description": "Built-in RFC 6749 Authorization Code + S256 PKCE identity server with RBAC scopes.",
            },
            {
                "id": "google",
                "name": "Google OAuth 2.0",
                "configured": google_ready,
                "supports_pkce": True,
                "authorize_url": "https://accounts.google.com/o/oauth2/v2/auth",
                "required_env": ["GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET"],
            },
            {
                "id": "github",
                "name": "GitHub OAuth 2.0",
                "configured": github_ready,
                "supports_pkce": False,
                "authorize_url": "https://github.com/login/oauth/authorize",
                "required_env": ["GITHUB_OAUTH_CLIENT_ID", "GITHUB_OAUTH_CLIENT_SECRET"],
            },
        ],
        "scope_catalog": SCOPE_CATALOG,
        "role_scopes": {role.value: scopes for role, scopes in ROLE_SCOPES.items()},
    }


@auth_router.get("/oauth/authorize")
async def oauth_authorize_endpoint(
    response_type: str = "code",
    client_id: str = "agentic-recommender-spa",
    redirect_uri: str = "http://localhost:8000/oauth/callback",
    scope: str = "openid profile email offline_access read:products run:recommend",
    state: str = "",
    code_challenge: str = "",
    code_challenge_method: str = "S256",
    provider: str = "local",
):
    """Validate OAuth 2.0 authorization request or redirect to external OAuth 2.0 provider."""
    if response_type != "code":
        raise HTTPException(status_code=400, detail="Only response_type=code is supported")

    try:
        client = oauth_store.validate_client_and_redirect(client_id, redirect_uri)
    except OAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.description) from exc

    if provider == "google":
        if not settings.google_oauth_client_id:
            raise HTTPException(
                status_code=501,
                detail="Google OAuth 2.0 is not configured. Set GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET in .env.",
            )
        params = urlencode(
            {
                "client_id": settings.google_oauth_client_id,
                "redirect_uri": settings.google_oauth_redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": f"google:{state}",
                "access_type": "offline",
                "prompt": "consent",
            }
        )
        return RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{params}")

    if provider == "github":
        if not settings.github_oauth_client_id:
            raise HTTPException(
                status_code=501,
                detail="GitHub OAuth 2.0 is not configured. Set GITHUB_OAUTH_CLIENT_ID and GITHUB_OAUTH_CLIENT_SECRET in .env.",
            )
        params = urlencode(
            {
                "client_id": settings.github_oauth_client_id,
                "redirect_uri": settings.github_oauth_redirect_uri,
                "scope": "read:user user:email",
                "state": f"github:{state}",
            }
        )
        return RedirectResponse(url=f"https://github.com/login/oauth/authorize?{params}")

    if code_challenge_method != "S256" or not code_challenge:
        raise HTTPException(status_code=400, detail="code_challenge and code_challenge_method=S256 are required")

    requested = [s for s in scope.split() if s in SCOPE_CATALOG]
    return {
        "client": client,
        "state": state,
        "redirect_uri": redirect_uri,
        "code_challenge": code_challenge,
        "code_challenge_method": code_challenge_method,
        "requested_scopes": [
            {"scope": s, "description": SCOPE_CATALOG[s]} for s in requested
        ],
    }


@auth_router.post("/oauth/authorize/decision")
async def oauth_authorize_decision(payload: OAuthAuthorizeDecisionRequest, request: Request):
    """Authenticate user credentials and issue an authorization code upon consent approval."""
    _login_ip_limiter.check(client_key(request))
    _login_limiter.check(f"{client_key(request)}:{payload.email.strip().lower()}")
    if not payload.approved:
        redirect_url = f"{payload.redirect_uri}?{urlencode({'error': 'access_denied', 'state': payload.state})}"
        return {"approved": False, "redirect_url": redirect_url}

    try:
        user = oauth_store.authenticate_credentials(payload.email, payload.password)
        code_entry = oauth_store.issue_authorization_code(
            user=user,
            client_id=payload.client_id,
            redirect_uri=payload.redirect_uri,
            requested_scope=payload.scope,
            state=payload.state,
            code_challenge=payload.code_challenge,
            code_challenge_method=payload.code_challenge_method,
        )
    except OAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"error": exc.error, "message": exc.description}) from exc

    redirect_url = f"{payload.redirect_uri}?{urlencode({'code': code_entry.code, 'state': payload.state})}"
    return {
        "approved": True,
        "code": code_entry.code,
        "state": payload.state,
        "granted_scopes": code_entry.scopes,
        "redirect_url": redirect_url,
    }


async def _exchange_external_oauth_code(provider: str, code: str) -> OAuthTokenResponse:
    """Exchange Google or GitHub authorization code for verified user identity and local JWT."""
    async with httpx.AsyncClient(timeout=12.0) as client:
        if provider == "google":
            if not settings.google_oauth_client_id or not settings.google_oauth_client_secret:
                raise OAuthError("server_error", "Google OAuth credentials are not configured", 501)
            token_res = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": settings.google_oauth_client_id,
                    "client_secret": settings.google_oauth_client_secret,
                    "redirect_uri": settings.google_oauth_redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            if token_res.status_code != 200:
                raise OAuthError("invalid_grant", "Google token exchange failed", 400)
            access_token = token_res.json().get("access_token")
            profile_res = await client.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if profile_res.status_code != 200:
                raise OAuthError("invalid_grant", "Failed to fetch Google user profile", 400)
            profile = profile_res.json()
            user = oauth_store.get_or_provision_external_user(
                email=profile["email"],
                name=profile.get("name", profile["email"]),
                provider="google",
                email_verified=bool(profile.get("email_verified", False)),
            )
            return oauth_store.issue_tokens_for_external_user(user)

        if provider == "github":
            if not settings.github_oauth_client_id or not settings.github_oauth_client_secret:
                raise OAuthError("server_error", "GitHub OAuth credentials are not configured", 501)
            token_res = await client.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json"},
                data={
                    "client_id": settings.github_oauth_client_id,
                    "client_secret": settings.github_oauth_client_secret,
                    "code": code,
                    "redirect_uri": settings.github_oauth_redirect_uri,
                },
            )
            if token_res.status_code != 200 or "access_token" not in token_res.json():
                raise OAuthError("invalid_grant", "GitHub token exchange failed", 400)
            gh_token = token_res.json()["access_token"]
            headers = {"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"}
            profile_res = await client.get("https://api.github.com/user", headers=headers)
            emails_res = await client.get("https://api.github.com/user/emails", headers=headers)
            profile = profile_res.json()
            email = profile.get("email")
            if not email and emails_res.status_code == 200:
                primary = next((e["email"] for e in emails_res.json() if e.get("primary")), None)
                email = primary or (emails_res.json()[0]["email"] if emails_res.json() else None)
            if not email:
                raise OAuthError("invalid_grant", "GitHub account has no accessible email", 400)
            user = oauth_store.get_or_provision_external_user(
                email=email,
                name=profile.get("name") or profile.get("login") or email,
                provider="github",
            )
            return oauth_store.issue_tokens_for_external_user(user)

    raise OAuthError("unsupported_grant_type", f"Unknown external provider '{provider}'", 400)


@auth_router.post("/oauth/token", response_model=OAuthTokenResponse)
async def oauth_token_endpoint(request: Request):
    """RFC 6749 OAuth 2.0 Token Endpoint supporting JSON and form-urlencoded bodies."""
    _token_limiter.check(client_key(request))
    content_type = request.headers.get("content-type", "")
    if "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
        form = await request.form()
        body: Dict[str, Any] = dict(form)
    else:
        body = await request.json()

    grant_type = body.get("grant_type")
    client_id = body.get("client_id", "agentic-recommender-spa")

    try:
        if grant_type == "authorization_code":
            provider = body.get("provider", "local")
            if provider in {"google", "github"}:
                return await _exchange_external_oauth_code(provider, body.get("code", ""))
            return oauth_store.exchange_authorization_code(
                code=body.get("code", ""),
                client_id=client_id,
                redirect_uri=body.get("redirect_uri", ""),
                code_verifier=body.get("code_verifier", ""),
            )
        if grant_type == "refresh_token":
            return oauth_store.exchange_refresh_token(
                refresh_token=body.get("refresh_token", ""),
                client_id=client_id,
            )
        if grant_type == "password":
            return oauth_store.exchange_password_grant(
                email=body.get("username") or body.get("email", ""),
                password=body.get("password", ""),
                requested_scope=body.get("scope", ""),
                client_id=client_id,
            )
        raise OAuthError("unsupported_grant_type", f"Unsupported grant_type '{grant_type}'", 400)
    except OAuthError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error": exc.error, "error_description": exc.description},
        ) from exc


@auth_router.post("/oauth/revoke")
async def oauth_revoke_endpoint(
    payload: RevokeRequest,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Revoke active access token and/or refresh token."""
    auth_header = request.headers.get("authorization", "")
    bearer_token = auth_header.split(" ", 1)[1].strip() if " " in auth_header else None
    oauth_store.revoke_token(
        access_token=payload.token or bearer_token,
        refresh_token=payload.refresh_token,
    )
    return {"revoked": True, "user_id": current_user.user_id}


@auth_router.post("/login", response_model=OAuthTokenResponse)
async def login_with_email(payload: LoginRequest, request: Request):
    """Sign in directly with verified Gmail / email and password, returning OAuth 2.0 JWT tokens."""
    _login_ip_limiter.check(client_key(request))
    _login_limiter.check(f"{client_key(request)}:{payload.email.strip().lower()}")
    try:
        return oauth_store.exchange_password_grant(
            email=payload.email,
            password=payload.password,
        )
    except OAuthError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error": exc.error, "message": exc.description},
        ) from exc


@auth_router.post("/register", response_model=RegisterResponse)
async def register_account(payload: RegisterRequest, request: Request):
    """Register a new account and dispatch a 6-digit Gmail/email verification code."""
    _register_limiter.check(client_key(request))
    try:
        return oauth_store.register_user(email=payload.email, name=payload.name, password=payload.password)
    except OAuthError as exc:
        if exc.error == "conflict":
            # Neutral response: do not confirm whether an account already exists.
            return RegisterResponse(
                verification_required=True,
                delivery="smtp",
                message=_GENERIC_REGISTER_MESSAGE,
            )
        raise HTTPException(status_code=exc.status_code, detail=exc.description) from exc


@auth_router.post("/verify-email", response_model=OAuthTokenResponse)
async def verify_email_address(payload: VerifyEmailRequest, request: Request):
    """Confirm the 6-digit Gmail/email verification code and sign the user in."""
    _verify_limiter.check(f"{client_key(request)}:{payload.email.strip().lower()}")
    try:
        return oauth_store.verify_email_code(email=payload.email, code=payload.code)
    except OAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.description) from exc


@auth_router.post("/resend-verification")
async def resend_verification(payload: ResendVerificationRequest, request: Request):
    """Re-send a fresh 6-digit verification code to an unverified email address."""
    _resend_limiter.check(f"{client_key(request)}:{payload.email.strip().lower()}")
    try:
        result = oauth_store.resend_verification_code(email=payload.email)
    except OAuthError:
        return {
            "already_verified": False,
            "delivery": "smtp",
            "message": _GENERIC_RESEND_MESSAGE,
            "dev_verification_code": None,
        }
    if result.get("already_verified"):
        return {
            "already_verified": False,
            "delivery": "smtp",
            "message": _GENERIC_RESEND_MESSAGE,
            "dev_verification_code": None,
        }
    return result


@auth_router.get("/me")
@auth_router.get("/oauth/userinfo")
async def get_authenticated_profile(current_user: AuthenticatedUser = Depends(get_current_user)):
    """Return authenticated user claims, role, granted scopes, and token metadata."""
    return {
        "sub": current_user.user_id,
        "user_id": current_user.user_id,
        "email": current_user.email,
        "name": current_user.name,
        "role": current_user.role.value,
        "scopes": current_user.scopes,
        "provider": current_user.provider,
        "email_verified": True,
        "token_jti": current_user.token_jti,
        "issued_at": current_user.issued_at,
        "expires_at": current_user.expires_at,
    }


@auth_router.get("/sessions")
async def list_oauth_sessions(current_user: AuthenticatedUser = Depends(get_current_user)):
    """List active and revoked OAuth sessions (all sessions for admins, own sessions otherwise)."""
    if "admin:users" in current_user.scopes:
        return {"sessions": oauth_store.list_sessions(user_id=None), "scope": "global"}
    return {"sessions": oauth_store.list_sessions(user_id=current_user.user_id), "scope": "self"}


@auth_router.get("/users", response_model=List[UserPublic])
async def list_registered_users(_: AuthenticatedUser = Depends(require_scopes("admin:users"))):
    """Admin-only RBAC endpoint listing all registered users and roles."""
    return oauth_store.list_users()


@auth_router.patch("/users/{user_id}/role", response_model=UserPublic)
async def change_user_role(
    user_id: str,
    payload: RoleUpdateRequest,
    _: AuthenticatedUser = Depends(require_scopes("admin:users")),
):
    """Admin-only RBAC endpoint updating a user's authorization role."""
    try:
        return oauth_store.update_user_role(user_id=user_id, new_role=payload.role)
    except OAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.description) from exc
