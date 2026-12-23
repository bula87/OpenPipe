"""Comprehensive security tests for OpenPipe backend hardening."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.rate_limit import rate_limiter
from app.core.security import (
    ADMIN_COOKIE_NAME,
    constant_time_equals,
    create_admin_session_token,
    decrypt_secret,
    encrypt_secret,
    get_or_create_setup_code,
    get_session_epoch,
    hash_password,
    is_encrypted_secret,
    set_session_epoch,
    validate_outbound_url,
    verify_admin_session_token,
    verify_password,
)
from app.core.settings import settings
from app.main import app


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    rate_limiter.reset()
    yield
    rate_limiter.reset()


def test_password_hash_and_verify():
    h = hash_password("SuperSecretPassword123!")
    assert h.startswith("pbkdf2_sha256$")
    assert verify_password("SuperSecretPassword123!", h) is True
    assert verify_password("WrongPassword", h) is False
    assert verify_password("", h) is False


def test_admin_session_token_roundtrip_and_tamper():
    tok = create_admin_session_token(ttl_hours=1)
    assert verify_admin_session_token(tok) is True
    assert verify_admin_session_token(tok + "tampered") is False
    assert verify_admin_session_token("v2.0.0.nonce.badsig") is False
    assert verify_admin_session_token("v1.9999999999.nonce.badsig") is False  # legacy format rejected
    assert verify_admin_session_token("") is False


def test_provider_secret_encryption_at_rest():
    raw = "sk-live-secret-1234567890"
    enc = encrypt_secret(raw)
    assert is_encrypted_secret(enc) is True
    assert enc != raw
    assert raw not in enc
    assert decrypt_secret(enc) == raw
    # Legacy plaintext stays readable
    assert decrypt_secret("sk-legacy-plain") == "sk-legacy-plain"


def test_ssrf_url_validator_blocks_private_and_metadata():
    # Always blocked
    for bad in (
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/api/v1/api-keys",
        "http://localhost:11434/v1",
        "http://host.docker.internal:8000",
        "http://10.0.0.5/v1",
        "http://192.168.1.1/v1",
        "http://172.16.0.10/v1",
        "file:///etc/passwd",
        "ftp://example.com/file",
    ):
        with pytest.raises(ValueError):
            validate_outbound_url(bad, allow_private=False)

    # Cloud metadata is STILL blocked even if allow_private=True
    with pytest.raises(ValueError):
        validate_outbound_url("http://169.254.169.254/latest/meta-data/", allow_private=True)

    # Localhost allowed ONLY when explicitly opted in
    assert validate_outbound_url("http://127.0.0.1:11434/v1", allow_private=True) == "http://127.0.0.1:11434/v1"


def test_all_studio_management_routes_require_admin_auth():
    with TestClient(app) as client:
        # Public health check still works
        assert client.get("/health").status_code == 200
        # Docs are disabled when debug=False
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404

        # Every Studio / Management endpoint must return 401 without Admin cookie
        protected = [
            ("GET", "/api/v1/pipelines"),
            ("GET", "/api/v1/providers"),
            ("POST", "/api/v1/providers/fetch-models"),
            ("GET", "/api/v1/api-keys"),
            ("POST", "/api/v1/api-keys"),
            ("GET", "/api/v1/chat-sessions"),
            ("GET", "/api/v1/chat-sessions/models"),
            ("POST", "/api/v1/chat-sessions/completions"),
            ("GET", "/api/v1/knowledge-bases"),
            ("GET", "/api/v1/runs"),
            ("GET", "/api/plugins/manifests"),
        ]
        for method, path in protected:
            resp = client.request(method, path)
            assert resp.status_code == 401, f"{method} {path} returned {resp.status_code} instead of 401"


def test_v1_gateway_fails_closed_without_api_key(monkeypatch):
    monkeypatch.setattr(settings, "allow_open_api_without_keys", False)
    with TestClient(app) as client:
        # Even with 0 API keys in DB, /v1/models and /v1/chat/completions must reject unauthenticated calls
        r1 = client.get("/v1/models")
        assert r1.status_code == 401
        r2 = client.post("/v1/chat/completions", json={"model": "any", "messages": [{"role": "user", "content": "hi"}]})
        assert r2.status_code == 401


def test_admin_setup_login_logout_flow():
    with TestClient(app) as client:
        st = client.get("/api/v1/auth/status").json()
        assert st["authenticated"] is False

        if not st["configured"]:
            # Too short password rejected
            bad = client.post("/api/v1/auth/setup", json={"password": "short", "setup_code": "x"})
            assert bad.status_code == 422

            # Correct password but WRONG setup code is rejected (prevents strangers claiming the instance)
            wrong = client.post(
                "/api/v1/auth/setup", json={"password": "TestAdminPassword!2026", "setup_code": "not-the-code"}
            )
            assert wrong.status_code == 403
            assert client.get("/api/v1/auth/status").json()["configured"] is False

            # Setup succeeds with the one-time code and sets HttpOnly cookie
            ok = client.post(
                "/api/v1/auth/setup",
                json={"password": "TestAdminPassword!2026", "setup_code": get_or_create_setup_code()},
            )
            assert ok.status_code == 201
            assert ADMIN_COOKIE_NAME in ok.cookies
            assert ok.json()["authenticated"] is True

            # Second setup attempt permanently blocked (403)
            again = client.post(
                "/api/v1/auth/setup",
                json={"password": "AnotherPassword!2026", "setup_code": get_or_create_setup_code()},
            )
            assert again.status_code == 403

            # Protected route now works with session cookie
            assert client.get("/api/v1/pipelines").status_code == 200

            # Logout clears cookie and blocks access again
            assert client.post("/api/v1/auth/logout").status_code == 204
            assert client.get("/api/v1/pipelines").status_code == 401

            # Wrong password fails
            assert client.post("/api/v1/auth/login", json={"password": "wrong"}).status_code == 401

            # Correct password logs back in
            login = client.post("/api/v1/auth/login", json={"password": "TestAdminPassword!2026"})
            assert login.status_code == 200
            assert client.get("/api/v1/pipelines").status_code == 200


def test_rate_limiter_enforces_limit():
    for _ in range(3):
        allowed, _ = rate_limiter.check("test_bucket", "client-1", limit=3, window_seconds=60)
        assert allowed is True
    allowed, retry = rate_limiter.check("test_bucket", "client-1", limit=3, window_seconds=60)
    assert allowed is False
    assert retry >= 1


# ── Second-pass audit regressions ────────────────────────────────────────────


def test_constant_time_equals_handles_non_ascii():
    # hmac.compare_digest(str, str) raises TypeError on non-ASCII; our helper must not.
    assert constant_time_equals("pässwörd-日本", "pässwörd-日本") is True
    assert constant_time_equals("pässwörd", "password") is False
    assert constant_time_equals("", "x") is False


def test_session_epoch_revokes_old_cookies():
    original = get_session_epoch()
    try:
        tok = create_admin_session_token(ttl_hours=1)
        assert verify_admin_session_token(tok) is True
        set_session_epoch(original + 1)  # what a password change does
        assert verify_admin_session_token(tok) is False
        assert verify_admin_session_token(create_admin_session_token(ttl_hours=1)) is True
    finally:
        set_session_epoch(original)


def test_ssrf_blocks_cgnat_and_numeric_ip_tricks():
    for bad in (
        "http://100.64.0.1/v1",  # CGNAT, not is_private but not global
        "http://2130706433/v1",  # decimal form of 127.0.0.1
        "http://0x7f000001/v1",  # hex form of 127.0.0.1
        "http://127.1/v1",
        "http://[::ffff:127.0.0.1]/v1",  # IPv4-mapped IPv6 loopback
        "http://[::1]/v1",
    ):
        with pytest.raises(ValueError):
            validate_outbound_url(bad, allow_private=False)


def test_client_ip_honors_x_real_ip_only_from_trusted_proxy():
    from starlette.requests import Request

    from app.core.rate_limit import get_client_ip

    def _req(headers, peer="9.9.9.9"):
        return Request({"type": "http", "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()], "client": (peer, 1)})

    # Untrusted direct peer: forwarding headers are ignored (no spoofing).
    assert get_client_ip(_req({"X-Forwarded-For": "1.2.3.4"})) == "9.9.9.9"
    assert get_client_ip(_req({"X-Forwarded-For": "1.2.3.4", "X-Real-IP": "5.6.7.8"})) == "9.9.9.9"
    # Trusted bundled Nginx peer: X-Real-IP is honored, X-Forwarded-For is still ignored.
    assert get_client_ip(_req({"X-Forwarded-For": "1.2.3.4", "X-Real-IP": "5.6.7.8"}, peer="127.0.0.1")) == "5.6.7.8"
    assert get_client_ip(_req({"X-Forwarded-For": "1.2.3.4"}, peer="127.0.0.1")) == "127.0.0.1"


def test_cookie_authenticated_writes_reject_cross_origin(client):
    evil = client.post("/api/v1/chat-sessions", json={"title": "x"}, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    same = client.post("/api/v1/chat-sessions", json={"title": "x"}, headers={"Origin": "http://testserver"})
    assert same.status_code == 201
    no_origin = client.post("/api/v1/chat-sessions", json={"title": "x"})  # curl-style clients send no Origin
    assert no_origin.status_code == 201


def test_cors_has_no_default_origins():
    assert settings.cors_origins == []


def test_external_errors_do_not_leak_upstream_details():
    from app.plugins.endpoints.openai_api.router import _public_error_text

    leaky = "Error connecting to LLM (gpt-4o): Client error '401' for url 'https://api.internal.corp/v1/chat/completions'"
    assert _public_error_text(True, "run-123", leaky) != leaky
    assert "internal.corp" not in _public_error_text(True, "run-123", leaky)
    assert "run-123" in _public_error_text(True, "run-123", leaky)
    assert _public_error_text(False, "run-123", leaky) == leaky  # admin Studio keeps full detail


def test_global_and_per_key_rate_limits(client):
    # 1. Update global defaults via UI settings endpoint
    upd = client.patch(
        "/api/v1/settings/gateway",
        json={
            "rate_limit_chat_per_min": 10,
            "rate_limit_chat_per_day": 500,
            "rate_limit_models_per_min": 2,
        },
    )
    assert upd.status_code == 200
    body = upd.json()
    assert body["rate_limit_chat_per_min"] == 10
    assert body["rate_limit_chat_per_day"] == 500
    assert body["rate_limit_models_per_min"] == 2

    # 2. Create a tightly-limited key (2 req/min, 10 req/day) and a higher-limit key (5 req/min)
    k_tight = client.post(
        "/api/v1/api-keys",
        json={"name": "Tight Key", "rate_limit_per_min": 2, "rate_limit_per_day": 10},
    )
    assert k_tight.status_code == 201
    tight_id = k_tight.json()["id"]
    tight_secret = k_tight.json()["key_plaintext"]
    assert k_tight.json()["rate_limit_per_min"] == 2
    assert k_tight.json()["rate_limit_per_day"] == 10

    k_wide = client.post(
        "/api/v1/api-keys",
        json={"name": "Wide Key", "rate_limit_per_min": 5, "rate_limit_per_day": 0},
    )
    assert k_wide.status_code == 201
    wide_id = k_wide.json()["id"]
    wide_secret = k_wide.json()["key_plaintext"]

    try:
        # Global /v1/models limit (2/min) blocks 3rd call for tight key
        for _ in range(2):
            assert client.get("/v1/models", headers={"Authorization": f"Bearer {tight_secret}"}).status_code == 200
        r_models_429 = client.get("/v1/models", headers={"Authorization": f"Bearer {tight_secret}"})
        assert r_models_429.status_code == 429
        assert "Retry-After" in r_models_429.headers

        # Per-key /v1/chat/completions limit (2/min): 2 calls pass rate limit (404 model_not_found), 3rd gets 429
        payload = {"model": "nonexistent-slug", "messages": [{"role": "user", "content": "hi"}]}
        for _ in range(2):
            r = client.post("/v1/chat/completions", json=payload, headers={"Authorization": f"Bearer {tight_secret}"})
            assert r.status_code == 404
        r3 = client.post("/v1/chat/completions", json=payload, headers={"Authorization": f"Bearer {tight_secret}"})
        assert r3.status_code == 429
        assert "Per-minute rate limit (2 req/min)" in r3.json()["error"]["message"]

        # Wide key (5/min) is unaffected by Tight Key's exhaustion
        for _ in range(3):
            r = client.post("/v1/chat/completions", json=payload, headers={"Authorization": f"Bearer {wide_secret}"})
            assert r.status_code == 404

        # Patch tight key to reset per-min to null (inherit global) and set daily cap = 1
        rate_limiter.reset()
        p = client.patch(
            f"/api/v1/api-keys/{tight_id}",
            json={"rate_limit_per_min": None, "rate_limit_per_day": 1},
        )
        assert p.status_code == 200
        assert p.json()["rate_limit_per_min"] is None
        assert p.json()["rate_limit_per_day"] == 1

        assert client.post("/v1/chat/completions", json=payload, headers={"Authorization": f"Bearer {tight_secret}"}).status_code == 404
        r_day = client.post("/v1/chat/completions", json=payload, headers={"Authorization": f"Bearer {tight_secret}"})
        assert r_day.status_code == 429
        assert "Daily rate limit (1 req/day)" in r_day.json()["error"]["message"]
    finally:
        client.delete(f"/api/v1/api-keys/{tight_id}")
        client.delete(f"/api/v1/api-keys/{wide_id}")
        client.patch(
            "/api/v1/settings/gateway",
            json={"rate_limit_chat_per_min": 60, "rate_limit_chat_per_day": 0, "rate_limit_models_per_min": 120},
        )
