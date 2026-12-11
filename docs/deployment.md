# Deployment Guide

## 1. First-run admin setup

If you did not set `OPENPIPE_ADMIN_PASSWORD`, OpenPipe prints a **one-time setup code** to the backend log on every start until an admin exists:

```bash
docker compose logs backend | grep "SETUP CODE"
```

Open the Studio, enter the code plus a password (min. 10 characters). Without the code nobody else can claim an unconfigured instance. **Do not expose a fresh instance to the internet before completing this step**, or set `OPENPIPE_ADMIN_PASSWORD` in `.env` up front.

## 2. HTTPS (required for internet exposure)

Terminate TLS in front of the `frontend` container (port `5173`). Example Caddyfile:

```
openpipe.example.com {
    reverse_proxy 127.0.0.1:5173
}
```

The bundled Nginx honours `X-Forwarded-Proto: https` from your proxy, so the admin cookie is issued with the `Secure` flag and `Strict-Transport-Security` is sent automatically.

## 3. Real client IPs behind a proxy / CDN

Rate limits are keyed on the client IP. Behind another proxy every request would otherwise look like it comes from that proxy. In [frontend/nginx.conf](../frontend/nginx.conf) uncomment and adapt:

```nginx
set_real_ip_from 172.16.0.0/12;   # your proxy's address range
real_ip_header   X-Forwarded-For; # or CF-Connecting-IP
real_ip_recursive on;
```

Only trust ranges you control. `X-Forwarded-For` sent by clients is otherwise ignored by the backend.

## 4. Secrets

| Variable | Purpose |
| :--- | :--- |
| `OPENPIPE_SECRET_KEY` | Signs admin session cookies. If unset, a random key is generated in the data volume. |
| `OPENPIPE_ENCRYPTION_KEY` | Fernet key for provider API keys at rest. **Set it via env** so a stolen volume/DB backup alone cannot decrypt them. |
| `OPENPIPE_ADMIN_PASSWORD` | Optional fixed admin password (skips setup screen). |
| `OPENPIPE_ADMIN_TOKEN` | Optional bearer token for scripts calling `/api/v1/*`. |

Changing the admin password in the UI revokes all other admin sessions.

## 5. Backups & retention

- Back up the `openpipe_data` volume (SQLite DB). Provider keys inside are encrypted, but chat history is not.
- Run traces keep prompts/responses; only the newest `MAX_STORED_RUNS` (default 5000) are retained.

## 6. Known limitations

- Rate limiting is in-process (single backend worker). Run one replica, or enforce limits at your edge for multi-replica setups.
- SSRF checks validate the resolved IP before each call but do not pin it for the connection (DNS-rebinding window). URLs are admin-configured, which limits exposure.
- There is no per-key token/cost quota; use `RATE_LIMIT_CHAT_PER_MIN` and provider-side spend limits.
- Admin sessions are stateless cookies (24h); "logout" clears the browser cookie but a copied cookie stays valid until expiry or the next password change.
- `react-router` 6.x has advisories (open-redirect / SSR / ReDoS); OpenPipe is a client-only SPA that never passes untrusted input to `redirect()`/`navigate()`, so exposure is minimal. Plan an upgrade to v7.
