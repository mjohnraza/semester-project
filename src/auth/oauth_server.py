"""OAuth 2.0 Authorization Server (RFC 6749 + PKCE RFC 7636) and RBAC Identity Store."""
import hashlib
import json
import logging
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlparse

from src.auth.email_service import send_verification_email
from src.data.persistence import atomic_write_json
from src.auth.oauth_state import oauth_state
from src.auth.security import (
    TokenValidationError,
    create_jwt,
    decode_jwt,
    hash_password,
    verify_password,
    verify_pkce_s256,
)
from src.config import settings
from src.models.auth import (
    ROLE_SCOPES,
    SCOPE_CATALOG,
    AuthenticatedUser,
    OAuthTokenResponse,
    RegisterResponse,
    UserPublic,
    UserRecord,
    UserRole,
)
from src.telemetry.otel_audit import audit_logger

logger = logging.getLogger(__name__)


class OAuthError(Exception):
    """Structured OAuth 2.0 error carrying standard error code and HTTP status."""

    def __init__(self, error: str, description: str, status_code: int = 400):
        super().__init__(description)
        self.error = error
        self.description = description
        self.status_code = status_code


@dataclass
class AuthorizationCodeEntry:
    code: str
    client_id: str
    redirect_uri: str
    user_id: str
    scopes: List[str]
    code_challenge: str
    code_challenge_method: str
    state: str
    expires_at: int
    used: bool = False


MAX_VERIFICATION_ATTEMPTS = 5


@dataclass
class ActiveSessionEntry:
    session_id: str
    user_id: str
    user_email: str
    role: UserRole
    client_id: str
    provider: str
    scopes: List[str]
    access_jti: str
    created_at: int
    expires_at: int
    revoked: bool = False


REGISTERED_CLIENTS: Dict[str, Dict[str, Any]] = {
    "agentic-recommender-spa": {
        "client_id": "agentic-recommender-spa",
        "client_name": "Agentic Recommender Editorial Studio",
        "client_type": "public",
        "grant_types": ["authorization_code", "refresh_token", "password"],
        "allowed_callback_paths": ["/oauth/callback"],
    },
    "agentic-recommender-cli": {
        "client_id": "agentic-recommender-cli",
        "client_name": "Agentic Recommender CLI",
        "client_type": "public",
        "grant_types": ["password", "refresh_token"],
        "allowed_callback_paths": ["/oauth/callback"],
    },
}


class OAuth2IdentityStore:
    """In-memory OAuth 2.0 token/code engine backed by persistent JSON user records."""

    def __init__(self, users_file: Optional[str] = None):
        self.users_file = Path(users_file or settings.users_data_file)
        self._lock = threading.RLock()
        self._users_by_id: Dict[str, UserRecord] = {}
        self._users_by_email: Dict[str, str] = {}
        self._auth_codes: Dict[str, AuthorizationCodeEntry] = {}
        self._sessions: Dict[str, ActiveSessionEntry] = {}
        self._email_verifications: Dict[str, tuple[str, int]] = {}
        self._email_verification_attempts: Dict[str, int] = {}
        self._load_or_seed_users()

    def _load_or_seed_users(self) -> None:
        with self._lock:
            if self.users_file.exists():
                try:
                    raw = json.loads(self.users_file.read_text(encoding="utf-8"))
                    migrated = False
                    for item in raw:
                        rec = UserRecord(**item)
                        if rec.id in {"usr_admin_01", "usr_analyst_01", "usr_viewer_01"} and not rec.email_verified:
                            rec.email_verified = True
                            migrated = True
                        self._users_by_id[rec.id] = rec
                        self._users_by_email[rec.email.lower()] = rec.id
                    if migrated:
                        self._save_users()
                    return
                except Exception as exc:
                    logger.warning("Failed to load %s, reseeding defaults: %s", self.users_file, exc)

            # Development-only seed accounts. Well-known passwords must never
            # exist outside a local environment, so seeding requires both a
            # development APP_ENV and an explicit SEED_DEV_USERS=true opt-in.
            environment = (settings.app_env or "development").strip().lower()
            if settings.seed_dev_users and environment in {
                "development",
                "dev",
                "test",
                "testing",
                "local",
            }:
                seed_specs = [
                    ("usr_admin_01", "admin@recommender.local", "Ada Sterling", UserRole.ADMIN, "AdminPass!2026"),
                    ("usr_analyst_01", "analyst@recommender.local", "Marcus Vance", UserRole.ANALYST, "AnalystPass!2026"),
                    ("usr_viewer_01", "viewer@recommender.local", "Elena Rostova", UserRole.VIEWER, "ViewerPass!2026"),
                ]
                for uid, email, name, role, pw in seed_specs:
                    pw_hash, salt = hash_password(pw)
                    rec = UserRecord(
                        id=uid,
                        email=email,
                        name=name,
                        role=role,
                        password_hash=pw_hash,
                        password_salt=salt,
                        provider="local",
                        email_verified=True,
                    )
                    self._users_by_id[rec.id] = rec
                    self._users_by_email[rec.email.lower()] = rec.id
                self._save_users()
                logger.warning(
                    "Seeded development accounts with well-known passwords because "
                    "SEED_DEV_USERS=true. Never enable this outside local development."
                )
            else:
                logger.warning(
                    "No user records found at %s and development seeding is disabled; "
                    "register an account or set SEED_DEV_USERS=true only in local development.",
                    self.users_file,
                )

    def _save_users(self) -> None:
        payload = [u.model_dump(mode="json") for u in self._users_by_id.values()]
        atomic_write_json(self.users_file, payload)

    @staticmethod
    def _to_public(user: UserRecord, scopes: Optional[List[str]] = None) -> UserPublic:
        granted = scopes if scopes is not None else list(ROLE_SCOPES.get(user.role, []))
        return UserPublic(
            id=user.id,
            email=user.email,
            name=user.name,
            role=user.role,
            provider=user.provider,
            email_verified=user.email_verified,
            scopes=granted,
            disabled=user.disabled,
            created_at=user.created_at,
        )

    @staticmethod
    def validate_client_and_redirect(client_id: str, redirect_uri: str) -> Dict[str, Any]:
        client = REGISTERED_CLIENTS.get(client_id)
        if not client:
            raise OAuthError("unauthorized_client", f"Unknown OAuth client_id '{client_id}'", 400)

        parsed = urlparse(redirect_uri)
        if parsed.scheme not in {"http", "https"}:
            raise OAuthError("invalid_request", "redirect_uri must use http or https", 400)
        if parsed.hostname not in {"localhost", "127.0.0.1"}:
            raise OAuthError("invalid_request", "redirect_uri host is not allowlisted", 400)
        if parsed.path not in client["allowed_callback_paths"]:
            raise OAuthError("invalid_request", "redirect_uri path does not match client registration", 400)
        return client

    @staticmethod
    def resolve_granted_scopes(role: UserRole, requested_scope_str: str) -> List[str]:
        """Intersect requested OAuth scopes with the role's permitted scopes (least privilege)."""
        allowed = set(ROLE_SCOPES.get(role, []))
        requested = [s.strip() for s in requested_scope_str.split() if s.strip()]
        if not requested:
            return list(ROLE_SCOPES.get(role, []))
        granted = [s for s in requested if s in SCOPE_CATALOG and s in allowed]
        if "openid" in allowed and "openid" not in granted:
            granted.insert(0, "openid")
        return granted

    def _issue_verification_code(self, user: UserRecord) -> tuple[str, str, Optional[str]]:
        code = f"{secrets.randbelow(900000) + 100000}"
        code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
        expires_at = int(time.time()) + settings.email_verification_ttl_seconds
        with self._lock:
            self._email_verifications[user.email.lower()] = (code_hash, expires_at)
            self._email_verification_attempts.pop(user.email.lower(), None)

        delivery, message = send_verification_email(user.email, user.name, code)
        dev_code = code if (delivery == "dev_preview" and settings.app_env == "development") else None
        return delivery, message, dev_code

    def register_user(self, email: str, name: str, password: str) -> RegisterResponse:
        """Create a new unverified local user and send a 6-digit email verification code."""
        normalized_email = email.strip().lower()
        if "@" not in normalized_email or "." not in normalized_email.split("@")[-1]:
            raise OAuthError("invalid_request", "Please provide a valid email address", 400)

        with self._lock:
            if normalized_email in self._users_by_email:
                raise OAuthError("conflict", "An account with this email already exists", 409)

            pw_hash, salt = hash_password(password)
            rec = UserRecord(
                id=f"usr_{secrets.token_hex(6)}",
                email=normalized_email,
                name=name.strip(),
                role=UserRole.ANALYST,
                password_hash=pw_hash,
                password_salt=salt,
                provider="local",
                email_verified=False,
            )
            self._users_by_id[rec.id] = rec
            self._users_by_email[normalized_email] = rec.id
            self._save_users()

        delivery, message, dev_code = self._issue_verification_code(rec)
        audit_logger.record_event(
            event_type="user_registered",
            agent_name="OAuth2Server",
            payload={"user_id": rec.id, "email": rec.email, "role": rec.role.value, "delivery": delivery},
        )
        return RegisterResponse(
            user=self._to_public(rec),
            verification_required=True,
            delivery=delivery,
            message=message,
            dev_verification_code=dev_code,
        )

    def resend_verification_code(self, email: str) -> Dict[str, Any]:
        normalized_email = email.strip().lower()
        with self._lock:
            uid = self._users_by_email.get(normalized_email)
            user = self._users_by_id.get(uid) if uid else None
        if not user:
            raise OAuthError("not_found", "No account found with this email address", 404)
        if user.email_verified:
            return {"already_verified": True, "message": "Email address is already verified."}
        delivery, message, dev_code = self._issue_verification_code(user)
        return {
            "already_verified": False,
            "delivery": delivery,
            "message": message,
            "dev_verification_code": dev_code,
        }

    def verify_email_code(self, email: str, code: str) -> OAuthTokenResponse:
        """Verify 6-digit email/Gmail code and return authenticated OAuth tokens."""
        normalized_email = email.strip().lower()
        provided_hash = hashlib.sha256(code.strip().encode("utf-8")).hexdigest()

        with self._lock:
            uid = self._users_by_email.get(normalized_email)
            user = self._users_by_id.get(uid) if uid else None
            if not user:
                raise OAuthError("not_found", "No account found for this email", 404)
            entry = self._email_verifications.get(normalized_email)
            if not entry:
                raise OAuthError("invalid_grant", "No pending verification code found; request a new code", 400)
            expected_hash, expires_at = entry
            if int(time.time()) >= expires_at:
                del self._email_verifications[normalized_email]
                raise OAuthError("invalid_grant", "Verification code has expired; please resend", 400)
            if not secrets.compare_digest(provided_hash, expected_hash):
                attempts = self._email_verification_attempts.get(normalized_email, 0) + 1
                self._email_verification_attempts[normalized_email] = attempts
                if attempts >= MAX_VERIFICATION_ATTEMPTS:
                    del self._email_verifications[normalized_email]
                    self._email_verification_attempts.pop(normalized_email, None)
                    raise OAuthError(
                        "invalid_grant",
                        "Too many incorrect verification attempts; request a new code",
                        429,
                    )
                raise OAuthError("invalid_grant", "Incorrect 6-digit verification code", 400)

            del self._email_verifications[normalized_email]
            user.email_verified = True
            self._save_users()

        audit_logger.record_event(
            event_type="email_verified",
            agent_name="OAuth2Server",
            payload={"user_id": user.id, "email": user.email},
        )
        return self._mint_tokens_for_user(user, list(ROLE_SCOPES.get(user.role, [])), "agentic-recommender-spa")

    def authenticate_credentials(self, email: str, password: str) -> UserRecord:
        normalized_email = email.strip().lower()
        with self._lock:
            uid = self._users_by_email.get(normalized_email)
            user = self._users_by_id.get(uid) if uid else None
        if not user or not verify_password(password, user.password_hash, user.password_salt):
            audit_logger.record_event(
                event_type="oauth_login_failed",
                agent_name="OAuth2Server",
                payload={"email": normalized_email, "reason": "invalid_credentials"},
                status="WARNING",
            )
            raise OAuthError("invalid_grant", "Invalid email or password", 401)
        if user.disabled:
            raise OAuthError("access_denied", "User account is disabled", 403)
        if not user.email_verified:
            raise OAuthError(
                "email_not_verified",
                "Please verify your email address with the 6-digit code before signing in",
                403,
            )
        return user

    def get_or_provision_external_user(
        self,
        email: str,
        name: str,
        provider: str,
        email_verified: bool = True,
    ) -> UserRecord:
        """Look up or provision a user authenticated via Google or GitHub OAuth 2.0."""
        if not email_verified:
            raise OAuthError(
                "email_not_verified",
                f"Your {provider.title()} account email must be verified before signing in",
                403,
            )
        normalized_email = email.strip().lower()
        with self._lock:
            uid = self._users_by_email.get(normalized_email)
            if uid and uid in self._users_by_id:
                user = self._users_by_id[uid]
                if user.disabled:
                    raise OAuthError("access_denied", "User account is disabled", 403)
                if not user.email_verified:
                    user.email_verified = True
                    self._save_users()
                return user

            pw_hash, salt = hash_password(secrets.token_urlsafe(32))
            rec = UserRecord(
                id=f"usr_{secrets.token_hex(6)}",
                email=normalized_email,
                name=name or normalized_email.split("@")[0],
                role=UserRole.ANALYST,
                password_hash=pw_hash,
                password_salt=salt,
                provider=provider,
                email_verified=True,
            )
            self._users_by_id[rec.id] = rec
            self._users_by_email[normalized_email] = rec.id
            self._save_users()
            return rec

    def issue_authorization_code(
        self,
        user: UserRecord,
        client_id: str,
        redirect_uri: str,
        requested_scope: str,
        state: str,
        code_challenge: str,
        code_challenge_method: str = "S256",
    ) -> AuthorizationCodeEntry:
        self.validate_client_and_redirect(client_id, redirect_uri)
        if code_challenge_method != "S256" or not code_challenge:
            raise OAuthError("invalid_request", "PKCE code_challenge_method=S256 is required", 400)

        granted_scopes = self.resolve_granted_scopes(user.role, requested_scope)
        code = f"ac_{secrets.token_urlsafe(32)}"
        entry = AuthorizationCodeEntry(
            code=code,
            client_id=client_id,
            redirect_uri=redirect_uri,
            user_id=user.id,
            scopes=granted_scopes,
            code_challenge=code_challenge,
            code_challenge_method=code_challenge_method,
            state=state,
            expires_at=int(time.time()) + settings.auth_code_ttl_seconds,
        )
        with self._lock:
            self._auth_codes[code] = entry

        audit_logger.record_event(
            event_type="oauth_authorization_code_issued",
            agent_name="OAuth2Server",
            payload={
                "user_id": user.id,
                "role": user.role.value,
                "client_id": client_id,
                "granted_scopes": granted_scopes,
            },
        )
        return entry

    def _mint_tokens_for_user(
        self,
        user: UserRecord,
        scopes: List[str],
        client_id: str,
        session_id: Optional[str] = None,
    ) -> OAuthTokenResponse:
        scope_str = " ".join(scopes)
        claims = {
            "sub": user.id,
            "email": user.email,
            "name": user.name,
            "role": user.role.value,
            "scope": scope_str,
            "provider": user.provider,
            "client_id": client_id,
        }
        access_token, jti, iat, exp = create_jwt(
            claims=claims,
            secret=settings.auth_secret_key,
            expires_in=settings.access_token_ttl_seconds,
            issuer=settings.auth_issuer,
            audience=settings.auth_audience,
        )

        id_token = None
        if "openid" in scopes:
            id_token, _, _, _ = create_jwt(
                claims={
                    "sub": user.id,
                    "email": user.email,
                    "name": user.name,
                    "role": user.role.value,
                    "provider": user.provider,
                },
                secret=settings.auth_secret_key,
                expires_in=settings.access_token_ttl_seconds,
                issuer=settings.auth_issuer,
                audience=client_id,
            )

        sid = session_id or f"sess_{secrets.token_hex(8)}"
        refresh_token = None
        if "offline_access" in scopes:
            refresh_token = f"rt_{secrets.token_urlsafe(36)}"
            rt_hash = hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()
            oauth_state.save_refresh_token(
                token_hash=rt_hash,
                user_id=user.id,
                client_id=client_id,
                scopes=scopes,
                session_id=sid,
                expires_at=int(time.time()) + settings.refresh_token_ttl_seconds,
            )

        with self._lock:
            self._sessions[sid] = ActiveSessionEntry(
                session_id=sid,
                user_id=user.id,
                user_email=user.email,
                role=user.role,
                client_id=client_id,
                provider=user.provider,
                scopes=scopes,
                access_jti=jti,
                created_at=iat,
                expires_at=exp,
            )

        return OAuthTokenResponse(
            access_token=access_token,
            token_type="Bearer",
            expires_in=settings.access_token_ttl_seconds,
            refresh_token=refresh_token,
            id_token=id_token,
            scope=scope_str,
            user=self._to_public(user, scopes=scopes),
        )

    def exchange_authorization_code(
        self,
        code: str,
        client_id: str,
        redirect_uri: str,
        code_verifier: str,
    ) -> OAuthTokenResponse:
        with self._lock:
            entry = self._auth_codes.get(code)
            if not entry:
                raise OAuthError("invalid_grant", "Authorization code not found", 400)
            if entry.used:
                raise OAuthError("invalid_grant", "Authorization code has already been redeemed", 400)
            if int(time.time()) >= entry.expires_at:
                raise OAuthError("invalid_grant", "Authorization code has expired", 400)
            if entry.client_id != client_id or entry.redirect_uri != redirect_uri:
                raise OAuthError("invalid_grant", "client_id or redirect_uri mismatch", 400)
            if not verify_pkce_s256(code_verifier, entry.code_challenge):
                raise OAuthError("invalid_grant", "PKCE code_verifier verification failed", 400)

            entry.used = True
            user = self._users_by_id.get(entry.user_id)
            if not user or user.disabled:
                raise OAuthError("invalid_grant", "User is unavailable or disabled", 401)

        token_resp = self._mint_tokens_for_user(user, entry.scopes, client_id)
        audit_logger.record_event(
            event_type="oauth_token_issued",
            agent_name="OAuth2Server",
            payload={
                "grant_type": "authorization_code",
                "user_id": user.id,
                "role": user.role.value,
                "scopes": entry.scopes,
            },
        )
        return token_resp

    def exchange_refresh_token(self, refresh_token: str, client_id: str) -> OAuthTokenResponse:
        rt_hash = hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()
        rt = oauth_state.get_refresh_token(rt_hash)
        if not rt or rt["revoked"]:
            raise OAuthError("invalid_grant", "Refresh token is invalid or revoked", 401)
        if int(time.time()) >= int(rt["expires_at"]):
            raise OAuthError("invalid_grant", "Refresh token has expired", 401)
        if rt["client_id"] != client_id:
            raise OAuthError("invalid_grant", "Refresh token client mismatch", 401)

        # Rotate refresh token and revoke previous access JWT if present
        oauth_state.revoke_refresh_token(rt_hash)
        with self._lock:
            old_session = self._sessions.get(rt["session_id"])
        if old_session:
            oauth_state.revoke_jti(old_session.access_jti, old_session.expires_at)

        with self._lock:
            user = self._users_by_id.get(rt["user_id"])
        if not user or user.disabled:
            raise OAuthError("invalid_grant", "User is unavailable or disabled", 401)

        # Recompute allowed scopes against user's current RBAC role
        effective_scopes = self.resolve_granted_scopes(user.role, rt["scopes"])

        token_resp = self._mint_tokens_for_user(user, effective_scopes, client_id, session_id=rt["session_id"])
        audit_logger.record_event(
            event_type="oauth_token_refreshed",
            agent_name="OAuth2Server",
            payload={"user_id": user.id, "role": user.role.value, "scopes": effective_scopes},
        )
        return token_resp

    def exchange_password_grant(
        self,
        email: str,
        password: str,
        requested_scope: str = "",
        client_id: str = "agentic-recommender-spa",
    ) -> OAuthTokenResponse:
        if client_id not in REGISTERED_CLIENTS:
            raise OAuthError("unauthorized_client", f"Unknown client_id '{client_id}'", 400)
        user = self.authenticate_credentials(email, password)
        scopes = self.resolve_granted_scopes(user.role, requested_scope)
        token_resp = self._mint_tokens_for_user(user, scopes, client_id)
        audit_logger.record_event(
            event_type="oauth_token_issued",
            agent_name="OAuth2Server",
            payload={"grant_type": "password", "user_id": user.id, "role": user.role.value, "scopes": scopes},
        )
        return token_resp

    def issue_tokens_for_external_user(self, user: UserRecord, client_id: str = "agentic-recommender-spa") -> OAuthTokenResponse:
        scopes = list(ROLE_SCOPES.get(user.role, []))
        return self._mint_tokens_for_user(user, scopes, client_id)

    def verify_access_token(self, token: str) -> AuthenticatedUser:
        try:
            payload = decode_jwt(
                token,
                secret=settings.auth_secret_key,
                expected_issuer=settings.auth_issuer,
                expected_audience=settings.auth_audience,
            )
        except TokenValidationError as exc:
            raise OAuthError("invalid_token", str(exc), 401) from exc

        jti = payload.get("jti", "")
        if oauth_state.is_jti_revoked(jti):
            raise OAuthError("invalid_token", "Access token has been revoked", 401)
        with self._lock:
            user = self._users_by_id.get(payload.get("sub", ""))
        if not user or user.disabled:
            raise OAuthError("invalid_token", "Token subject no longer active", 401)

        scope_str = payload.get("scope", "")
        scopes = [s for s in scope_str.split() if s]
        return AuthenticatedUser(
            user_id=user.id,
            email=user.email,
            name=user.name,
            role=UserRole(payload.get("role", user.role.value)),
            scopes=scopes,
            provider=payload.get("provider", user.provider),
            token_jti=jti,
            issued_at=payload["iat"],
            expires_at=payload["exp"],
        )

    def revoke_token(self, access_token: Optional[str] = None, refresh_token: Optional[str] = None) -> None:
        with self._lock:
            if access_token:
                try:
                    payload = decode_jwt(
                        access_token,
                        secret=settings.auth_secret_key,
                        expected_issuer=settings.auth_issuer,
                        expected_audience=settings.auth_audience,
                    )
                    jti = payload.get("jti")
                    if jti:
                        oauth_state.revoke_jti(
                            jti,
                            int(payload.get("exp", time.time() + settings.access_token_ttl_seconds)),
                        )
                        for sess in self._sessions.values():
                            if sess.access_jti == jti:
                                sess.revoked = True
                except TokenValidationError:
                    pass

            if refresh_token:
                rt_hash = hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()
                rt = oauth_state.revoke_refresh_token(rt_hash)
                if rt:
                    sess = self._sessions.get(rt["session_id"])
                    if sess:
                        sess.revoked = True
                        oauth_state.revoke_jti(sess.access_jti, sess.expires_at)

        audit_logger.record_event(
            event_type="oauth_token_revoked",
            agent_name="OAuth2Server",
            payload={"access_revoked": bool(access_token), "refresh_revoked": bool(refresh_token)},
        )

    def list_users(self) -> List[UserPublic]:
        with self._lock:
            return [self._to_public(u) for u in self._users_by_id.values()]

    def update_user_role(self, user_id: str, new_role: UserRole) -> UserPublic:
        with self._lock:
            user = self._users_by_id.get(user_id)
            if not user:
                raise OAuthError("not_found", f"User '{user_id}' not found", 404)
            user.role = new_role
            self._save_users()
        audit_logger.record_event(
            event_type="rbac_role_updated",
            agent_name="OAuth2Server",
            payload={"target_user_id": user_id, "new_role": new_role.value},
        )
        return self._to_public(user)

    def list_sessions(self, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        now = int(time.time())
        with self._lock:
            items = []
            for s in self._sessions.values():
                if user_id and s.user_id != user_id:
                    continue
                items.append(
                    {
                        "session_id": s.session_id,
                        "user_id": s.user_id,
                        "user_email": s.user_email,
                        "role": s.role.value,
                        "client_id": s.client_id,
                        "provider": s.provider,
                        "scopes": s.scopes,
                        "created_at": datetime.fromtimestamp(s.created_at, tz=timezone.utc).isoformat(),
                        "expires_at": datetime.fromtimestamp(s.expires_at, tz=timezone.utc).isoformat(),
                        "active": (not s.revoked) and (now < s.expires_at),
                        "revoked": s.revoked,
                    }
                )
            return list(reversed(items))


oauth_store = OAuth2IdentityStore()
