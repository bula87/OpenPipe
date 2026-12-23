# Security Policy

## Built-In Security Architecture

OpenPipe is designed to safely expose custom LLM pipelines to external users while keeping administration isolated:

- **Separated Auth Planes**:
  - **Studio & Management APIs (`/api/v1/*`, `/api/plugins/*`)** require Administrator authentication via PBKDF2-HMAC-SHA256 (600,000 iterations) password verification and HMAC-SHA256 signed `HttpOnly`, `SameSite=Lax` (and `Secure` over HTTPS) session cookies—or an optional `OPENPIPE_ADMIN_TOKEN`.
  - **External OpenAI Gateway (`/v1/models`, `/v1/chat/completions`)** fails closed (`ALLOW_OPEN_API_WITHOUT_KEYS=false`) and authenticates clients via SHA-256 hashed Bearer API keys with constant-time comparison and per-key `allowed_models` scoping.
- **API-Key Session Isolation**: External `/v1/chat/completions` sessions are namespaced per API key (`key_<id>:<session_id>`) so keys cannot access Studio sessions or other keys' working memory, progression state, or user settings.
- **Encryption at Rest**: Upstream LLM & embedding provider API keys are encrypted with Fernet (`enc:v1:...`) in the database.
- **First-Run Claim Protection**: An unconfigured instance requires a one-time setup code printed to the server log, so a stranger cannot take over a freshly exposed instance.
- **Session Revocation & CSRF Defence**: Changing the admin password revokes all other sessions; cookie-authenticated writes also require a same-host `Origin`.
- **Error Hygiene**: External `/v1` clients receive a generic error plus a run ID; upstream URLs/provider details stay in the admin-only Runs & Traces.
- **Least Privilege**: The API container runs as an unprivileged user with all Linux capabilities dropped and `no-new-privileges`; client IPs come from `X-Real-IP` only when the direct TCP peer is a configured trusted reverse proxy (`TRUSTED_PROXIES` / `OPENPIPE_TRUSTED_PROXIES`); spoofable `X-Forwarded-For` from clients is ignored, and `X-Forwarded-Proto` is trusted only from those proxies.
- **SSRF Protection**: Outbound HTTP requests (provider discovery, connectivity tests, LLM/embedding/STT/TTS calls, External API Caller) resolve and validate all IPs, then **pin the validated IP on the TCP connection** to prevent DNS-rebinding TOCTOU; redirects are disabled and loopback, RFC1918 private networks, `file://`, and cloud metadata endpoints (`169.254.169.254`) are blocked.
- **Rate Limiting & Payload Caps**: Both Nginx and the FastAPI backend enforce sliding-window rate limits and bounded in-memory state; request/upload sizes, chat message counts, per-session persisted message history (`MAX_MESSAGES_PER_SESSION`, default 2000), and RAG upload chunk caps are configurable and bounded.
- **Edge & Frontend Hardening**: Backend port `8000` is internal-only inside Docker; `/docs` and `/openapi.json` are disabled when `DEBUG=false`; Nginx enforces `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and `Permissions-Policy` (including on standalone `/sw.js` and `/manifest.webmanifest` locations). All Markdown rendering uses safe React elements without `dangerouslySetInnerHTML`, only `http(s)` links become anchors, and `<lang:xx>` spans are rendered as safe React nodes.

## Production Internet Deployment Checklist

Before exposing OpenPipe to the public internet:
1. **Terminate HTTPS (TLS)** in front of the `frontend` container (e.g., Caddy, Nginx + Let's Encrypt, Traefik, or Cloudflare Tunnel).
2. **Copy `.env.example` to `.env`** and generate strong random values for `OPENPIPE_SECRET_KEY` and `OPENPIPE_ENCRYPTION_KEY`.
3. **Keep defaults**: `DEBUG=false`, `ALLOW_OPEN_API_WITHOUT_KEYS=false`, and `OPENPIPE_ALLOW_PRIVATE_URLS=false` (set `true` only if connecting to a local Ollama/vLLM server).
4. **Configure your Admin password** immediately on first visit (or set `OPENPIPE_ADMIN_PASSWORD` in `.env`).
5. **Scope external API keys** to specific allowed pipelines via the **API Keys** page.

See [docs/deployment.md](docs/deployment.md) for TLS, reverse-proxy, secrets, and known limitations.

## Reporting a Vulnerability

If you discover a security vulnerability, please **do not** open a public GitHub issue. Instead, report it privately via GitHub Security Advisories (or contact the repository maintainer directly) with steps to reproduce. We will acknowledge reports promptly and coordinate a fix before public disclosure.
