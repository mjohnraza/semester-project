"""Authentication, OAuth 2.0, and Role-Based Access Control (RBAC) schemas."""
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from src.models.product import DigitalProduct


class UserRole(str, Enum):
    """Supported authorization roles ordered by privilege."""

    VIEWER = "viewer"
    ANALYST = "analyst"
    ADMIN = "admin"


SCOPE_CATALOG: Dict[str, str] = {
    "openid": "Verify your user identity and OAuth subject claim",
    "profile": "Read your display name and assigned authorization role",
    "email": "Read your verified account email address",
    "offline_access": "Issue refresh tokens to renew sessions without re-entering credentials",
    "read:products": "Browse the verified digital product catalog and saved shortlist",
    "write:saved": "Save and remove digital products in your personal shortlist",
    "run:recommend": "Execute the 5-agent RAG + LoRA recommendation workflow",
    "read:evaluate": "View comparative model evaluation benchmarks (Zero-shot, RAG, LoRA)",
    "read:audit": "Inspect OpenTelemetry audit traces and agent latency logs",
    "write:crawl": "Trigger live Firecrawl/Playwright scraping and catalog indexing",
    "admin:lora": "Inspect LoRA adapter weights and trigger fine-tuning jobs",
    "admin:users": "View users, update RBAC roles, and revoke active OAuth sessions",
}


ROLE_SCOPES: Dict[UserRole, List[str]] = {
    UserRole.VIEWER: [
        "openid",
        "profile",
        "email",
        "offline_access",
        "read:products",
    ],
    UserRole.ANALYST: [
        "openid",
        "profile",
        "email",
        "offline_access",
        "read:products",
        "write:saved",
        "run:recommend",
        "read:evaluate",
        "read:audit",
    ],
    UserRole.ADMIN: list(SCOPE_CATALOG.keys()),
}


class UserRecord(BaseModel):
    """Internal persisted user record including salted PBKDF2 password hash."""

    id: str
    email: str
    name: str
    role: UserRole = UserRole.ANALYST
    password_hash: str
    password_salt: str
    provider: str = "local"
    email_verified: bool = False
    disabled: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class UserPublic(BaseModel):
    """Public-safe user representation returned to clients."""

    id: str
    email: str
    name: str
    role: UserRole
    provider: str = "local"
    email_verified: bool = False
    scopes: List[str] = Field(default_factory=list)
    disabled: bool = False
    created_at: datetime


class RegisterRequest(BaseModel):
    """Self-service user registration payload."""

    email: str = Field(..., min_length=3, max_length=254)
    name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)


class LoginRequest(BaseModel):
    """Standard email/Gmail + password sign-in payload."""

    email: str
    password: str


class VerifyEmailRequest(BaseModel):
    """6-digit email / Gmail verification payload."""

    email: str
    code: str = Field(..., min_length=6, max_length=6)


class ResendVerificationRequest(BaseModel):
    """Request to re-issue a 6-digit Gmail/email verification code."""

    email: str


class RegisterResponse(BaseModel):
    """Response after signup containing verification delivery status.

    ``user`` is omitted for the neutral response returned when an address may
    already be registered, so the API does not disclose account existence.
    """

    user: Optional[UserPublic] = None
    verification_required: bool = True
    delivery: str  # "smtp" or "dev_preview"
    message: str
    dev_verification_code: Optional[str] = None


class OAuthAuthorizeDecisionRequest(BaseModel):
    """Consent decision posted from the OAuth 2.0 Authorization Consent screen."""

    email: str
    password: str
    client_id: str
    redirect_uri: str
    scope: str = "openid profile email read:products run:recommend"
    state: str
    code_challenge: str
    code_challenge_method: str = "S256"
    approved: bool = True


class OAuthTokenResponse(BaseModel):
    """RFC 6749 OAuth 2.0 Token response."""

    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    refresh_token: Optional[str] = None
    id_token: Optional[str] = None
    scope: str
    user: UserPublic


class RevokeRequest(BaseModel):
    """RFC 7009 token revocation payload."""

    token: Optional[str] = None
    refresh_token: Optional[str] = None


class RoleUpdateRequest(BaseModel):
    """Admin RBAC role change payload."""

    role: UserRole


class AuthenticatedUser(BaseModel):
    """Validated token identity injected into FastAPI route dependencies."""

    user_id: str
    email: str
    name: str
    role: UserRole
    scopes: List[str]
    provider: str = "local"
    token_jti: str
    issued_at: int
    expires_at: int


class SavedProductCreate(BaseModel):
    """Request to bookmark a product in a user's personal shortlist."""

    product_id: str
    note: Optional[str] = Field(default=None, max_length=500)


class SavedProductRecord(BaseModel):
    """User-scoped saved product shortlist item."""

    user_id: str
    product_id: str
    note: Optional[str] = None
    saved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class VaultItemCreate(BaseModel):
    """Request to save any product (live web or catalog) into the user's Vault."""

    product: DigitalProduct
    note: Optional[str] = Field(default=None, max_length=500)


class VaultItemRecord(BaseModel):
    """Persisted Vault item containing full product snapshot."""

    user_id: str
    product_id: str
    product: DigitalProduct
    note: Optional[str] = None
    saved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class HistoryEntryRecord(BaseModel):
    """Persisted search and viewing history record for a user."""

    id: str
    user_id: str
    query: str
    result_count: int
    top_items: List[Dict[str, Any]] = Field(default_factory=list)
    viewed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
