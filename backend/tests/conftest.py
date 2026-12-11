"""Pytest configuration with isolated temporary SQLite database per test session."""
from __future__ import annotations

import os
import re
import socket
import tempfile

_REAL_GETADDRINFO = socket.getaddrinfo

_tmp_dir = tempfile.mkdtemp(prefix="openpipe_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp_dir}/test.db"
os.environ["OPENPIPE_DATA_DIR"] = _tmp_dir
os.environ["ALLOW_OPEN_API_WITHOUT_KEYS"] = "true"

import pytest
from fastapi.testclient import TestClient

from app.core.security import ADMIN_COOKIE_NAME, create_admin_session_token
from app.main import app


@pytest.fixture(autouse=True)
def _fast_mock_dns(monkeypatch):
    """Avoid real DNS lookups for synthetic mock hostnames (e.g. mock-llm, primary, custom.local) in unit tests."""
    def _fake_getaddrinfo(host, port, *args, **kwargs):
        # Numeric / IP-literal hosts keep real resolution so SSRF tests exercise the real parser
        if re.fullmatch(r"[0-9a-fx.:\[\]]+", str(host), re.I):
            return _REAL_GETADDRINFO(host, port, *args, **kwargs)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", int(port or 80)))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        c.cookies.set(ADMIN_COOKIE_NAME, create_admin_session_token(ttl_hours=2))
        yield c
