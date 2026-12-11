# Contributing to OpenPipe

Thank you for considering contributing to **OpenPipe**! Contributions of all sizes—bug fixes, new pipeline nodes, documentation improvements, and UI polish—are welcome.

## Local Development Setup

### Prerequisites
- Python 3.11+
- Node.js 20+
- Docker & Docker Compose (optional, recommended for full-stack testing)

### 1. Install Dependencies
```bash
make install
```

### 2. Run Backend & Frontend in Dev Mode
In separate terminals:
```bash
make dev-backend    # FastAPI on http://127.0.0.1:8000 (DEBUG=true enables /docs)
make dev-frontend   # Vite dev server on http://127.0.0.1:5173
```

### 3. Run Tests & Type Checks
```bash
# Run backend pytest + frontend Vitest
make test

# Or run backend tests inside the Docker image
make test-docker

# TypeScript type-check & production Vite build
make lint
```

## Adding a New Drop-In Plugin Node

OpenPipe auto-discovers plugins placed under `backend/app/plugins/<category>/<plugin_name>/`:
- `plugin.py`: Subclass `BasePlugin`, implement `get_manifest()` and `execute_node(...)`.
- `router.py` *(optional)*: Export a FastAPI `router` (all non-`/v1` routers are automatically protected by Admin auth).
- `models.py` *(optional)*: Define SQLAlchemy models inheriting from `app.models.base.Base`.

See [docs/plugins-and-nodes.md](docs/plugins-and-nodes.md) for a complete walkthrough.

## Adding a UI Translation

OpenPipe defaults to English (`en`) and includes Polish (`pl`) and Spanish (`es`). Adding a new language takes 3 steps:
1. Copy `frontend/src/i18n/locales/en.ts` to `frontend/src/i18n/locales/<code >.ts` (e.g. `de.ts` or `fr.ts`) and translate every string (TypeScript enforces complete keys via `TranslationDict`).
2. Register the new locale in `AVAILABLE_LOCALES`, `LOCALE_BUNDLES`, and `LocaleCode` in `frontend/src/i18n/index.ts`.
3. Run `cd frontend && npm run test -- --run` to verify no keys are missing or empty.

## Pull Request Guidelines
1. Fork the repository and create a feature branch from `main`.
2. Add or update unit tests (`backend/tests/` or `frontend/src/**/__tests__/`).
3. Ensure `make test` and `make lint` pass with zero errors.
4. Never commit `.env` files, real API keys, or local `.db` files.
5. Keep PR descriptions concise with clear reproduction/verification steps.
