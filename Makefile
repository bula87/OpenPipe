.PHONY: install dev-backend dev-frontend test test-docker lint docker-up docker-down

BACKEND_DIR := backend
FRONTEND_DIR := frontend

install:
	python3 -m venv $(BACKEND_DIR)/.venv
	$(BACKEND_DIR)/.venv/bin/pip install --upgrade pip
	$(BACKEND_DIR)/.venv/bin/pip install -r $(BACKEND_DIR)/requirements-dev.txt
	cd $(FRONTEND_DIR) && npm install

dev-backend:
	cd $(BACKEND_DIR) && DEBUG=true .venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

dev-frontend:
	cd $(FRONTEND_DIR) && npm run dev -- --host 127.0.0.1 --port 5173

test:
	cd $(BACKEND_DIR) && .venv/bin/pytest -v
	cd $(FRONTEND_DIR) && npm run test

test-docker:
	docker run --rm -e PYTHONPATH=/app -v $(CURDIR)/$(BACKEND_DIR)/tests:/app/tests openpipe-backend sh -c "pip install --no-cache-dir pytest pytest-asyncio && pytest -v"
	cd $(FRONTEND_DIR) && npm run test

lint:
	cd $(FRONTEND_DIR) && npm run build

docker-up:
	docker compose up -d --build

docker-down:
	docker compose down
