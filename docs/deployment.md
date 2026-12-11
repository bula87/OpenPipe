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

## 7. Deploying on a NAS (UGreen, Synology, TrueNAS) + Cloudflare Tunnel

### Option A: Pull pre-built GHCR images (recommended)
Every push to `main` publishes multi-arch (`linux/amd64`, `linux/arm64`) images to GitHub Container Registry:
- `ghcr.io/bula87/openpipe-backend:latest`
- `ghcr.io/bula87/openpipe-frontend:latest`

If your NAS Docker UI does not support `.env` files (e.g., UGreen UGOS Pro), paste the Compose configuration below directly into **Docker → Projects** with your secrets inline:

```yaml
services:
  backend:
    image: ghcr.io/bula87/openpipe-backend:latest
    container_name: openpipe-backend
    expose:
      - "8000"
    environment:
      - OPENPIPE_DATA_DIR=/app/data
      - DATABASE_URL=sqlite:////app/data/openpipe.db
      - DEBUG=false
      - ALLOW_OPEN_API_WITHOUT_KEYS=false
      - OPENPIPE_ALLOW_PRIVATE_URLS=false
      - RATE_LIMIT_CHAT_PER_MIN=60
      - RATE_LIMIT_MODELS_PER_MIN=120
      - OPENPIPE_ADMIN_PASSWORD=REPLACE_WITH_STRONG_PASSWORD_10_PLUS_CHARS
      - OPENPIPE_SECRET_KEY=REPLACE_WITH_RANDOM_SECRET
      - OPENPIPE_ENCRYPTION_KEY=REPLACE_WITH_FERNET_KEY
    volumes:
      - openpipe_data:/app/data
    restart: unless-stopped
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    cap_add:
      - CHOWN
      - SETUID
      - SETGID
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"]
      interval: 15s
      timeout: 5s
      retries: 5

  frontend:
    image: ghcr.io/bula87/openpipe-frontend:latest
    container_name: openpipe-frontend
    ports:
      - "5173:80"
    depends_on:
      backend:
        condition: service_healthy
    restart: unless-stopped
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    cap_add:
      - CHOWN
      - SETUID
      - SETGID
      - NET_BIND_SERVICE
      - DAC_OVERRIDE

volumes:
  openpipe_data:
```

### Option B: Offline build & `.tar` import
Build locally and export both images to a single archive (`.tar` files are git-ignored so they will never be committed by mistake):

```bash
docker compose build
docker save -o openpipe-images.tar openpipe-backend:latest openpipe-frontend:latest
```

Import `openpipe-images.tar` in your NAS Docker UI, and change the `image:` lines above to `openpipe-backend:latest` and `openpipe-frontend:latest`.

### Exposing via Cloudflare Tunnel (`cloudflared`)
1. Point your Cloudflare Tunnel public hostname (e.g. `openpipe.example.com`) to `http://<NAS-IP>:5173` (or `http://frontend:80` if `cloudflared` shares the Docker network).
2. **Real client IPs**: In `frontend/nginx.conf`, uncomment the `set_real_ip_from` block and set `real_ip_header CF-Connecting-IP;` so per-IP rate limits apply to each visitor rather than the `cloudflared` container.
3. **HTTPS & cookies**: Cloudflare sets `X-Forwarded-Proto: https`, which OpenPipe's Nginx preserves so Admin cookies automatically get `Secure` and HSTS is enabled.
4. **Do not put Cloudflare Access in front of `/v1/*`** — external OpenAI SDK/app clients authenticate directly with Bearer API keys.
