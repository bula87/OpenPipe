"""Core security utilities: Admin auth, PBKDF2 password hashing, Fernet encryption, and SSRF protection."""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import logging
import os
import secrets
import socket
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request, status

from app.core.settings import settings

logger = logging.getLogger(__name__)

ADMIN_COOKIE_NAME = "openpipe_admin_session"
_ENC_PREFIX = "enc:v1:"
_PBKDF2_ITERATIONS = 600_000

_cached_secret_key: Optional[bytes] = None
_cached_fernet: Optional[Fernet] = None

# Bumped whenever the admin password changes so every previously issued session cookie is revoked.
_session_epoch: int = 0

# One-time first-run setup code (printed to server logs) so a stranger cannot claim an unconfigured instance.
_setup_code: Optional[str] = None


def constant_time_equals(a: str, b: str) -> bool:
    """Constant-time string comparison that is safe for non-ASCII input."""
    return hmac.compare_digest((a or "").encode("utf-8"), (b or "").encode("utf-8"))


def get_session_epoch() -> int:
    return _session_epoch


def set_session_epoch(value: int) -> None:
    global _session_epoch
    _session_epoch = int(value)


def get_or_create_setup_code() -> str:
    global _setup_code
    if _setup_code is None:
        _setup_code = secrets.token_urlsafe(12)
    return _setup_code


def verify_setup_code(candidate: Optional[str]) -> bool:
    if _setup_code is None or not candidate:
        return False
    return constant_time_equals(candidate.strip(), _setup_code)


def clear_setup_code() -> None:
    global _setup_code
    _setup_code = None

# Cloud metadata endpoints always blocked, even if private LAN URLs are opted in for Ollama
_ALWAYS_BLOCKED_NETWORKS = (
    ipaddress.ip_network("169.254.169.254/32"),
    ipaddress.ip_network("169.254.170.2/32"),
    ipaddress.ip_network("fd00:ec2::254/128"),
)


def _get_secret_key_bytes() -> bytes:
    """Return a persistent 32-byte server secret key for HMAC cookies and key derivation."""
    global _cached_secret_key
    if settings.openpipe_secret_key:
        return hashlib.sha256(settings.openpipe_secret_key.encode("utf-8")).digest()

    if _cached_secret_key is not None:
        return _cached_secret_key

    data_dir = settings.ensure_data_dir()
    key_file = Path(data_dir) / ".openpipe_secret_key"
    try:
        if key_file.exists():
            raw = key_file.read_text(encoding="utf-8").strip()
            if raw:
                _cached_secret_key = hashlib.sha256(raw.encode("utf-8")).digest()
                return _cached_secret_key
        generated = secrets.token_urlsafe(48)
        key_file.write_text(generated, encoding="utf-8")
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
        _cached_secret_key = hashlib.sha256(generated.encode("utf-8")).digest()
        return _cached_secret_key
    except OSError as exc:
        logger.error(
            "Could not persist secret key file in OPENPIPE_DATA_DIR (%s); using an EPHEMERAL key. "
            "Admin sessions and encrypted provider API keys will become unreadable after restart. "
            "Set OPENPIPE_SECRET_KEY (and OPENPIPE_ENCRYPTION_KEY) or fix data directory permissions.",
            exc,
        )
        _cached_secret_key = secrets.token_bytes(32)
        return _cached_secret_key


def _get_fernet() -> Fernet:
    global _cached_fernet
    if settings.openpipe_encryption_key:
        raw = settings.openpipe_encryption_key.strip().encode("utf-8")
        try:
            return Fernet(raw)
        except Exception:
            derived = base64.urlsafe_b64encode(hashlib.sha256(raw).digest())
            return Fernet(derived)
    if _cached_fernet is None:
        derived = base64.urlsafe_b64encode(
            hashlib.sha256(b"openpipe-provider-enc-v1:" + _get_secret_key_bytes()).digest()
        )
        _cached_fernet = Fernet(derived)
    return _cached_fernet


def reset_security_caches() -> None:
    """Reset cached keys (useful in unit tests)."""
    global _cached_secret_key, _cached_fernet
    _cached_secret_key = None
    _cached_fernet = None


# ── Password Hashing (PBKDF2-HMAC-SHA256) ────────────────────────────────────


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return (
        f"pbkdf2_sha256${_PBKDF2_ITERATIONS}$"
        f"{base64.urlsafe_b64encode(salt).decode('ascii')}$"
        f"{base64.urlsafe_b64encode(dk).decode('ascii')}"
    )


def verify_password(password: str, stored_hash: str) -> bool:
    if not password or not stored_hash:
        return False
    try:
        algo, iters_s, salt_b64, dk_b64 = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iters = int(iters_s)
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(dk_b64.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


# ── Signed Admin Session Cookie ──────────────────────────────────────────────


def create_admin_session_token(ttl_hours: Optional[int] = None) -> str:
    ttl = ttl_hours if ttl_hours is not None else settings.admin_session_ttl_hours
    exp = int(time.time()) + max(300, int(ttl * 3600))
    nonce = secrets.token_urlsafe(16)
    payload = f"v2.{exp}.{_session_epoch}.{nonce}"
    sig = hmac.new(_get_secret_key_bytes(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_admin_session_token(token: Optional[str]) -> bool:
    if not token:
        return False
    parts = token.strip().split(".")
    if len(parts) != 5 or parts[0] != "v2":
        return False
    version, exp_s, epoch_s, nonce, provided_sig = parts
    try:
        exp = int(exp_s)
        epoch = int(epoch_s)
    except ValueError:
        return False
    if exp < int(time.time()) or epoch != _session_epoch:
        return False
    payload = f"{version}.{exp_s}.{epoch_s}.{nonce}"
    expected_sig = hmac.new(_get_secret_key_bytes(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided_sig, expected_sig)


def is_admin_authenticated(request: Request) -> bool:
    """Return True if the request carries a valid Admin cookie or configured OPENPIPE_ADMIN_TOKEN."""
    # 1. Optional headless Admin Bearer token (when OPENPIPE_ADMIN_TOKEN env var is set)
    if settings.openpipe_admin_token:
        auth_header = request.headers.get("authorization") or ""
        parts = auth_header.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            if constant_time_equals(parts[1].strip(), settings.openpipe_admin_token):
                return True

    # 2. Signed HttpOnly session cookie
    cookie_val = request.cookies.get(ADMIN_COOKIE_NAME)
    return verify_admin_session_token(cookie_val)


def _bearer_admin_token_valid(request: Request) -> bool:
    if not settings.openpipe_admin_token:
        return False
    parts = (request.headers.get("authorization") or "").strip().split(None, 1)
    return len(parts) == 2 and parts[0].lower() == "bearer" and constant_time_equals(
        parts[1].strip(), settings.openpipe_admin_token
    )


def _origin_matches_host(request: Request) -> bool:
    """CSRF defence-in-depth: a browser-supplied Origin must match the host being served."""
    origin = request.headers.get("origin")
    if not origin:
        return True  # non-browser clients (curl, scripts) do not send Origin
    origin_host = (urlparse(origin).hostname or "").lower()
    req_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "")
    req_host = req_host.split(",")[0].strip().rsplit(":", 1)[0].strip("[]").lower() if req_host.count(":") <= 1 else req_host.lower()
    if origin_host and origin_host == req_host:
        return True
    allowed = {(urlparse(o).hostname or "").lower() for o in settings.cors_origins}
    return origin_host in allowed


async def require_admin_auth(request: Request) -> None:
    """FastAPI dependency protecting all /api/v1/* Studio & Management endpoints."""
    if not is_admin_authenticated(request):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin authentication required.",
        )
    if (
        request.method not in ("GET", "HEAD", "OPTIONS")
        and not _bearer_admin_token_valid(request)
        and not _origin_matches_host(request)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-origin request blocked.",
        )


def is_trusted_proxy_address(host: Optional[str]) -> bool:
    """Return True when the direct TCP peer is a configured trusted reverse proxy."""
    peer = (host or "").strip().strip("[]")
    if not peer:
        return False
    raw = (settings.trusted_proxies or "").strip()
    if raw == "*":
        return True
    entries = [e.strip() for e in raw.split(",") if e.strip()]
    for entry in entries:
        if entry.lower() == peer.lower():
            return True
        try:
            net = ipaddress.ip_network(entry, strict=False)
            if ipaddress.ip_address(peer) in net:
                return True
        except ValueError:
            continue
    return False


def is_https_request(request: Request) -> bool:
    peer = request.client.host if request.client else None
    if is_trusted_proxy_address(peer):
        proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        if proto == "https":
            return True
    return request.url.scheme == "https"


# ── Provider Secret Encryption at Rest ───────────────────────────────────────


def encrypt_secret(value: Optional[str]) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    if raw.startswith(_ENC_PREFIX):
        return raw
    token = _get_fernet().encrypt(raw.encode("utf-8")).decode("ascii")
    return f"{_ENC_PREFIX}{token}"


def decrypt_secret(value: Optional[str]) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    if not raw.startswith(_ENC_PREFIX):
        # Legacy plaintext secret — still readable until migrated
        return raw
    token = raw[len(_ENC_PREFIX):].encode("ascii")
    try:
        return _get_fernet().decrypt(token).decode("utf-8")
    except InvalidToken:
        logger.error("Failed to decrypt provider secret — check OPENPIPE_ENCRYPTION_KEY / OPENPIPE_SECRET_KEY")
        return ""


def is_encrypted_secret(value: Optional[str]) -> bool:
    return bool(value and str(value).startswith(_ENC_PREFIX))


# ── Outbound SSRF URL Validation ─────────────────────────────────────────────


def _check_ip_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_private: bool) -> None:
    # Always block cloud metadata endpoints
    for net in _ALWAYS_BLOCKED_NETWORKS:
        if ip in net:
            raise ValueError(f"Blocked cloud metadata address: {ip}")

    if allow_private:
        return

    # `not is_global` also covers CGNAT 100.64.0.0/10, benchmarking ranges, and other non-routable blocks
    if (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        raise ValueError(
            f"Blocked non-public IP address ({ip}). Set OPENPIPE_ALLOW_PRIVATE_URLS=true to allow local/LAN endpoints."
        )


def resolve_validated_target(url: str, *, allow_private: Optional[bool] = None) -> tuple[str, str]:
    """Validate an outbound HTTP(S) URL and return `(cleaned_url, pinned_ip)`.

    DNS is resolved once here; callers that pin the returned IP when connecting avoid
    DNS-rebinding TOCTOU. All resolved addresses are still checked against the SSRF policy.
    """
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("URL must use http:// or https:// scheme.")
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ValueError("URL must include a valid hostname.")

    allow_priv = settings.openpipe_allow_private_urls if allow_private is None else allow_private

    if not allow_priv and hostname in ("localhost", "localhost.localdomain", "host.docker.internal"):
        raise ValueError(
            f"Blocked local hostname '{hostname}'. Set OPENPIPE_ALLOW_PRIVATE_URLS=true to allow local endpoints."
        )

    # Check literal IP first
    try:
        ip = ipaddress.ip_address(hostname)
        _check_ip_allowed(ip, allow_priv)
        return cleaned, str(ip)
    except ValueError as exc:
        if "Blocked" in str(exc):
            raise

    # Resolve DNS and inspect all returned IPs
    try:
        infos = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve hostname '{hostname}': {exc}") from exc

    if not infos:
        raise ValueError(f"No IP addresses resolved for hostname '{hostname}'.")

    pinned_ip = ""
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        ip_str = sockaddr[0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        _check_ip_allowed(ip_obj, allow_priv)
        if not pinned_ip:
            pinned_ip = str(ip_obj)

    if not pinned_ip:
        raise ValueError(f"No usable IP addresses resolved for hostname '{hostname}'.")

    return cleaned, pinned_ip


def validate_outbound_url(url: str, *, allow_private: Optional[bool] = None) -> str:
    """Validate an outbound HTTP(S) URL against SSRF to private/loopback/metadata hosts."""
    cleaned, _ = resolve_validated_target(url, allow_private=allow_private)
    return cleaned
