"""Tests for OAuth 2.0 PKCE authentication, token lifecycle, and RBAC scope authorization."""
import hashlib
import secrets
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.app import app
from src.auth.security import base64url_encode
from src.config import settings

client = TestClient(app)


def _generate_pkce_pair():
    verifier = base64url_encode(secrets.token_bytes(48))
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64url_encode(digest)
    return verifier, challenge


def _pkce_login(email: str, password: str, scope: str = "openid profile email offline_access read:products write:saved run:recommend read:evaluate read:audit write:crawl admin:lora admin:users"):
    verifier, challenge = _generate_pkce_pair()
    state = secrets.token_hex(12)
    redirect_uri = "http://localhost:8000/oauth/callback"

    auth_check = client.get(
        "/api/auth/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": "agentic-recommender-spa",
            "redirect_uri": redirect_uri,
            "scope": scope,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    assert auth_check.status_code == 200

    decision = client.post(
        "/api/auth/oauth/authorize/decision",
        json={
            "email": email,
            "password": password,
            "client_id": "agentic-recommender-spa",
            "redirect_uri": redirect_uri,
            "scope": scope,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "approved": True,
        },
    )
    assert decision.status_code == 200
    code = decision.json()["code"]
    return verifier, redirect_uri, code


def test_oauth_discovery_and_providers():
    disc = client.get("/api/auth/.well-known/openid-configuration")
    assert disc.status_code == 200
    disc_data = disc.json()
    assert "S256" in disc_data["code_challenge_methods_supported"]
    assert "authorization_code" in disc_data["grant_types_supported"]

    prov = client.get("/api/auth/oauth/providers")
    assert prov.status_code == 200
    providers = {p["id"]: p for p in prov.json()["providers"]}
    assert providers["local"]["configured"] is True
    assert "google" in providers
    assert "github" in providers


def test_pkce_authorization_code_flow_and_replay_protection():
    verifier, redirect_uri, code = _pkce_login("analyst@recommender.local", "AnalystPass!2026")

    # Wrong verifier must fail
    bad_exchange = client.post(
        "/api/auth/oauth/token",
        json={
            "grant_type": "authorization_code",
            "client_id": "agentic-recommender-spa",
            "redirect_uri": redirect_uri,
            "code": code,
            "code_verifier": "x" * 50,
        },
    )
    assert bad_exchange.status_code == 400

    # Valid PKCE verifier succeeds
    good_exchange = client.post(
        "/api/auth/oauth/token",
        json={
            "grant_type": "authorization_code",
            "client_id": "agentic-recommender-spa",
            "redirect_uri": redirect_uri,
            "code": code,
            "code_verifier": verifier,
        },
    )
    assert good_exchange.status_code == 200
    tokens = good_exchange.json()
    assert tokens["token_type"] == "Bearer"
    assert tokens["user"]["role"] == "analyst"
    assert "run:recommend" in tokens["scope"]
    # Least-privilege narrowing: analyst cannot obtain admin scopes even when requested
    assert "admin:lora" not in tokens["scope"]
    assert "write:crawl" not in tokens["scope"]

    # Replaying the authorization code must fail
    replay = client.post(
        "/api/auth/oauth/token",
        json={
            "grant_type": "authorization_code",
            "client_id": "agentic-recommender-spa",
            "redirect_uri": redirect_uri,
            "code": code,
            "code_verifier": verifier,
        },
    )
    assert replay.status_code == 400


def test_refresh_token_rotation_and_revocation():
    verifier, redirect_uri, code = _pkce_login("viewer@recommender.local", "ViewerPass!2026")
    res = client.post(
        "/api/auth/oauth/token",
        json={
            "grant_type": "authorization_code",
            "client_id": "agentic-recommender-spa",
            "redirect_uri": redirect_uri,
            "code": code,
            "code_verifier": verifier,
        },
    ).json()

    access_1 = res["access_token"]
    refresh_1 = res["refresh_token"]

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {access_1}"})
    assert me.status_code == 200
    assert me.json()["role"] == "viewer"

    # Rotate refresh token
    rotated = client.post(
        "/api/auth/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": "agentic-recommender-spa",
            "refresh_token": refresh_1,
        },
    )
    assert rotated.status_code == 200
    access_2 = rotated.json()["access_token"]
    refresh_2 = rotated.json()["refresh_token"]
    assert access_2 != access_1
    assert refresh_2 != refresh_1

    # Old refresh token must be invalid after rotation
    reused_old_rt = client.post(
        "/api/auth/oauth/token",
        json={
            "grant_type": "refresh_token",
            "client_id": "agentic-recommender-spa",
            "refresh_token": refresh_1,
        },
    )
    assert reused_old_rt.status_code == 401

    # Revoke access_2 and confirm immediate 401 rejection
    revoke = client.post(
        "/api/auth/oauth/revoke",
        json={"token": access_2, "refresh_token": refresh_2},
        headers={"Authorization": f"Bearer {access_2}"},
    )
    assert revoke.status_code == 200

    me_after = client.get("/api/auth/me", headers={"Authorization": f"Bearer {access_2}"})
    assert me_after.status_code == 401


def test_rbac_scope_authorization_enforcement():
    # Unauthenticated requests to protected endpoints return 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/saved").status_code == 401
    assert client.post("/api/crawl?url=https://example.com").status_code == 401
    assert client.post("/api/lora/train").status_code == 401

    # Tampered JWT returns 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer invalid.jwt.token"}).status_code == 401

    # Viewer lacks read:audit, read:evaluate, write:saved, write:crawl, admin:lora, admin:users
    v_tokens = client.post(
        "/api/auth/oauth/token",
        json={
            "grant_type": "password",
            "username": "viewer@recommender.local",
            "password": "ViewerPass!2026",
        },
    ).json()
    v_headers = {"Authorization": f"Bearer {v_tokens['access_token']}"}
    assert client.get("/api/products", headers=v_headers).status_code == 200
    assert client.get("/api/audit", headers=v_headers).status_code == 403
    assert client.get("/api/evaluate", headers=v_headers).status_code == 403
    assert client.post("/api/crawl?url=https://example.com", headers=v_headers).status_code == 403
    assert client.post("/api/lora/train", headers=v_headers).status_code == 403
    assert client.get("/api/auth/users", headers=v_headers).status_code == 403

    # Analyst can run recommend, audit, evaluate, saved shortlist, but NOT admin endpoints
    a_tokens = client.post(
        "/api/auth/oauth/token",
        json={
            "grant_type": "password",
            "username": "analyst@recommender.local",
            "password": "AnalystPass!2026",
        },
    ).json()
    a_headers = {"Authorization": f"Bearer {a_tokens['access_token']}"}
    assert client.get("/api/audit", headers=a_headers).status_code == 200
    assert client.post("/api/saved", json={"product_id": "qdrant-vector-db", "note": "Top pick"}, headers=a_headers).status_code == 200
    saved = client.get("/api/saved", headers=a_headers).json()
    assert saved["count"] >= 1
    assert client.delete("/api/saved/qdrant-vector-db", headers=a_headers).status_code == 200
    assert client.post("/api/lora/train", headers=a_headers).status_code == 403
    assert client.get("/api/auth/users", headers=a_headers).status_code == 403

    # Admin can access user management and LoRA training
    admin_tokens = client.post(
        "/api/auth/oauth/token",
        json={
            "grant_type": "password",
            "username": "admin@recommender.local",
            "password": "AdminPass!2026",
        },
    ).json()
    admin_headers = {"Authorization": f"Bearer {admin_tokens['access_token']}"}
    users_res = client.get("/api/auth/users", headers=admin_headers)
    assert users_res.status_code == 200
    assert len(users_res.json()) >= 3
    lora_res = client.post("/api/lora/train", headers=admin_headers)
    # Training is disabled here and no base model is configured, so the API must
    # refuse honestly instead of returning fabricated training metrics.
    assert lora_res.status_code == 501
    assert lora_res.json()["detail"]["error"] == "lora_training_unavailable"

    status_res = client.get("/api/lora/status", headers=admin_headers)
    assert status_res.status_code == 200
    assert status_res.json()["adapter_loaded"] is False
    assert status_res.json()["base_model_available"] is False
    assert "training_ready" in status_res.json()


def test_login_rate_limit_blocks_credential_stuffing():
    # Per-account throttle: the 11th attempt within the window is rejected.
    for _ in range(10):
        client.post(
            "/api/auth/login",
            json={"email": "viewer@recommender.local", "password": "wrong-password"},
        )

    limited = client.post(
        "/api/auth/login",
        json={"email": "viewer@recommender.local", "password": "ViewerPass!2026"},
    )
    assert limited.status_code == 429
    assert limited.json()["detail"]["error"] == "rate_limited"
    assert int(limited.headers["Retry-After"]) >= 1


def test_user_registration_role_update_and_spa_serving():
    # Register a new unique Gmail account -> requires 6-digit email verification
    unique_email = f"researcher_{secrets.token_hex(4)}@gmail.com"
    reg_res = client.post(
        "/api/auth/register",
        json={
            "email": unique_email,
            "name": "Test Researcher",
            "password": "StrongPassword!2026",
        },
    )
    assert reg_res.status_code == 200
    reg_data = reg_res.json()
    created_user = reg_data["user"]
    assert created_user["role"] == "analyst"
    assert created_user["email_verified"] is False
    assert reg_data["verification_required"] is True
    dev_code = reg_data["dev_verification_code"]
    assert dev_code and len(dev_code) == 6

    # Unverified user cannot log in yet
    blocked_login = client.post(
        "/api/auth/login",
        json={"email": unique_email, "password": "StrongPassword!2026"},
    )
    assert blocked_login.status_code == 403

    # Wrong verification code fails
    bad_verify = client.post(
        "/api/auth/verify-email",
        json={"email": unique_email, "code": "000000"},
    )
    assert bad_verify.status_code == 400

    # Valid verification code verifies user and returns JWT tokens
    good_verify = client.post(
        "/api/auth/verify-email",
        json={"email": unique_email, "code": dev_code},
    )
    assert good_verify.status_code == 200
    verify_tokens = good_verify.json()
    assert verify_tokens["user"]["email_verified"] is True
    assert "access_token" in verify_tokens

    # Verified user can now sign in normally
    ok_login = client.post(
        "/api/auth/login",
        json={"email": unique_email, "password": "StrongPassword!2026"},
    )
    assert ok_login.status_code == 200

    # Duplicate registration returns a neutral acknowledgement (no account enumeration)
    dup_res = client.post(
        "/api/auth/register",
        json={
            "email": unique_email,
            "name": "Duplicate",
            "password": "StrongPassword!2026",
        },
    )
    assert dup_res.status_code == 200
    dup_data = dup_res.json()
    assert dup_data["user"] is None
    assert dup_data["dev_verification_code"] is None
    assert "verification code has been sent" in dup_data["message"]

    # Resending to an unknown address is equally neutral

    # Admin can promote/demote role
    admin_tokens = client.post(
        "/api/auth/oauth/token",
        json={
            "grant_type": "password",
            "username": "admin@recommender.local",
            "password": "AdminPass!2026",
        },
    ).json()
    admin_headers = {"Authorization": f"Bearer {admin_tokens['access_token']}"}
    role_res = client.patch(
        f"/api/auth/users/{created_user['id']}/role",
        json={"role": "viewer"},
        headers=admin_headers,
    )
    assert role_res.status_code == 200
    assert role_res.json()["role"] == "viewer"

    # Built React SPA serves / and client-side routes while /api/* 404s cleanly
    import re
    root_res = client.get("/")
    assert root_res.status_code == 200
    assert "text/html" in root_res.headers.get("content-type", "")
    asset_paths = re.findall(r'/assets/[^"\'&]+', root_res.text)
    assert len(asset_paths) >= 2
    for asset_path in asset_paths:
        assert client.get(asset_path).status_code == 200

    oauth_route_res = client.get("/oauth/authorize")
    assert oauth_route_res.status_code == 200
    assert "text/html" in oauth_route_res.headers.get("content-type", "")

    api_404 = client.get("/api/nonexistent-endpoint")
    assert api_404.status_code == 404


def test_auth0_config_and_rs256_verification(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric import rsa
    import jwt as pyjwt
    import time
    from src.auth.auth0_verifier import auth0_verifier

    cfg = client.get("/api/auth/auth0/config")
    assert cfg.status_code == 200
    assert "configured" in cfg.json()

    # Generate ephemeral RSA keypair and simulate Auth0 RS256 token verification
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    monkeypatch.setattr(settings, "auth0_domain", "demo-tenant.us.auth0.com")
    monkeypatch.setattr(settings, "auth0_client_id", "demo_client_123")
    monkeypatch.setattr(settings, "auth0_audience", "")

    class _FakeSigningKey:
        key = public_key

    class _FakeJWKSClient:
        def get_signing_key_from_jwt(self, _token):
            return _FakeSigningKey()

    monkeypatch.setattr(auth0_verifier, "_get_jwks_client", lambda _domain: _FakeJWKSClient())

    now = int(time.time())
    rs256_token = pyjwt.encode(
        {
            "sub": "google-oauth2|1099887766",
            "email": "auth0_google_user@gmail.com",
            "name": "Auth0 Google User",
            "email_verified": True,
            "iss": "https://demo-tenant.us.auth0.com/",
            "aud": "demo_client_123",
            "iat": now,
            "exp": now + 3600,
        },
        private_key,
        algorithm="RS256",
    )

    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {rs256_token}"})
    assert me_res.status_code == 200
    me_data = me_res.json()
    assert me_data["email"] == "auth0_google_user@gmail.com"
    assert me_data["provider"] == "google"
    assert me_data["email_verified"] is True

