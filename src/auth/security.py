"""Cryptographic primitives for password hashing, PKCE (RFC 7636), and JWT (RFC 7519)."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Dict, Optional, Tuple


class TokenValidationError(ValueError):
    """Raised when a JWT fails structural, signature, issuer, audience, or expiry checks."""


def base64url_encode(data: bytes) -> str:
    """Encode raw bytes using unpadded URL-safe Base64 (RFC 4648 Section 5)."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def base64url_decode(encoded: str) -> bytes:
    """Decode unpadded URL-safe Base64 string back to bytes."""
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def hash_password(password: str, salt: Optional[str] = None) -> Tuple[str, str]:
    """Derive a salted PBKDF2-HMAC-SHA256 password hash."""
    salt_hex = salt or os.urandom(16).hex()
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt_hex),
        200_000,
    )
    return derived.hex(), salt_hex


def verify_password(password: str, expected_hash: str, salt: str) -> bool:
    """Constant-time verification of a plaintext password against its stored PBKDF2 hash."""
    computed_hash, _ = hash_password(password, salt=salt)
    return hmac.compare_digest(computed_hash, expected_hash)


def verify_pkce_s256(code_verifier: str, code_challenge: str) -> bool:
    """Validate an OAuth 2.0 PKCE code_verifier against an S256 code_challenge."""
    if not code_verifier or not code_challenge or len(code_verifier) < 43 or len(code_verifier) > 128:
        return False
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    expected = base64url_encode(digest)
    return hmac.compare_digest(expected, code_challenge)


def create_jwt(
    claims: Dict[str, Any],
    secret: str,
    expires_in: int,
    issuer: str,
    audience: str,
) -> Tuple[str, str, int, int]:
    """Create a signed HS256 JWT returning (token, jti, issued_at, expires_at)."""
    now = int(time.time())
    exp = now + expires_in
    jti = secrets.token_hex(16)

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        **claims,
        "iss": issuer,
        "aud": audience,
        "iat": now,
        "exp": exp,
        "jti": jti,
    }

    header_b64 = base64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    payload_b64 = base64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    sig_b64 = base64url_encode(signature)

    return f"{header_b64}.{payload_b64}.{sig_b64}", jti, now, exp


def decode_jwt(
    token: str,
    secret: str,
    expected_issuer: Optional[str] = None,
    expected_audience: Optional[str] = None,
) -> Dict[str, Any]:
    """Verify and decode an HS256 JWT, raising TokenValidationError on any tampering or expiry."""
    parts = token.split(".")
    if len(parts) != 3:
        raise TokenValidationError("Malformed JWT structure")

    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(base64url_decode(header_b64))
        payload = json.loads(base64url_decode(payload_b64))
        provided_sig = base64url_decode(sig_b64)
    except Exception as exc:
        raise TokenValidationError("Invalid Base64 or JSON in JWT") from exc

    if header.get("alg") != "HS256":
        raise TokenValidationError("Unsupported JWT algorithm")

    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise TokenValidationError("Invalid JWT signature")

    now = int(time.time())
    exp = payload.get("exp")
    if not isinstance(exp, int) or now >= exp:
        raise TokenValidationError("Token has expired")

    if expected_issuer and payload.get("iss") != expected_issuer:
        raise TokenValidationError("Invalid token issuer")
    if expected_audience and payload.get("aud") != expected_audience:
        raise TokenValidationError("Invalid token audience")

    return payload
