"""Startup schema self-check idempotency and SSRF DNS-rebinding / proxy trust tests."""
from __future__ import annotations

import asyncio
import socket

import httpcore
import httpx
from sqlalchemy import create_engine, inspect, text

from app.core import outbound_http
from app.core.schema_checks import ensure_columns, ensure_index, table_columns
from app.core.security import is_https_request, resolve_validated_target


def test_ensure_columns_and_index_are_idempotent(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'schema.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE widgets (id INTEGER PRIMARY KEY)"))

    cols = [("name", "VARCHAR(64) NOT NULL DEFAULT ''"), ("count", "INTEGER NOT NULL DEFAULT 0")]
    ensure_columns(engine, "widgets", cols)
    assert {"id", "name", "count"}.issubset(table_columns(engine, "widgets"))

    # Second call must be a safe no-op (startup self-check runs on every boot).
    ensure_columns(engine, "widgets", cols)
    assert {"id", "name", "count"}.issubset(table_columns(engine, "widgets"))

    # Missing table is a no-op, never an exception.
    ensure_columns(engine, "does_not_exist", cols)

    ensure_index(engine, "widgets", "ix_widgets_name", "CREATE INDEX ix_widgets_name ON widgets (name)")
    ensure_index(engine, "widgets", "ix_widgets_name", "CREATE INDEX ix_widgets_name ON widgets (name)")
    indexes = {i["name"] for i in inspect(engine).get_indexes("widgets")}
    assert "ix_widgets_name" in indexes
    ensure_index(engine, "does_not_exist", "ix_nope", "CREATE INDEX ix_nope ON does_not_exist (id)")


def test_safe_outbound_transport_pins_validated_ip_and_blocks_dns_rebinding(monkeypatch):
    """resolve_validated_target is called once per request and the TCP backend uses that exact IP."""
    calls: list[str] = []

    def fake_getaddrinfo(host, port, *args, **kwargs):
        calls.append(str(host))
        # First resolution returns a public IP; a rebinding attacker would return loopback next.
        if len(calls) == 1:
            ip = "93.184.216.34"
        else:
            ip = "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, int(port or 80)))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    cleaned, pinned = resolve_validated_target("http://rebind.example/path", allow_private=False)
    assert cleaned == "http://rebind.example/path"
    assert pinned == "93.184.216.34"

    # Now exercise the real transport with a fake connection pool capturing the pinned IP + Host header.
    transport = outbound_http.SafeOutboundTransport(allow_private=False)
    captured: dict = {}

    class FakePool:
        async def handle_async_request(self, core_req):
            captured["url_host"] = core_req.url.host.decode()
            return httpcore.Response(200, headers=[(b"content-type", b"text/plain")], content=b"pinned-ok")

        async def aclose(self):
            pass

    def fake_get_pool(request, pinned_ip):
        captured["pinned_ip"] = pinned_ip
        return FakePool()

    monkeypatch.setattr(transport, "_get_pool", fake_get_pool)
    calls.clear()

    async def _run():
        async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
            return await client.get("http://rebind.example/ok")

    resp = asyncio.run(_run())
    assert resp.status_code == 200
    assert resp.text == "pinned-ok"
    # DNS was resolved exactly once by the transport and the original Host was preserved for TLS/SNI.
    assert calls == ["rebind.example"]
    assert captured["pinned_ip"] == "93.184.216.34"
    assert captured["url_host"] == "rebind.example"


def test_safe_outbound_transport_never_follows_redirects(monkeypatch):
    seen: list[str] = []

    class RedirectPool:
        async def handle_async_request(self, core_req):
            seen.append(core_req.url.host.decode())
            return httpcore.Response(302, headers=[(b"location", b"http://169.254.169.254/latest/meta-data/")], content=b"")

        async def aclose(self):
            pass

    async def _run():
        client = outbound_http.make_safe_async_client(timeout=5.0)
        assert client.follow_redirects is False
        monkeypatch.setattr(client._transport, "_get_pool", lambda request, pinned_ip: RedirectPool())
        try:
            return await client.get("http://example.com/redirect")
        finally:
            await client.aclose()

    resp = asyncio.run(_run())
    assert resp.status_code == 302
    assert seen == ["example.com"]


def test_https_request_trusts_forwarded_proto_only_from_trusted_proxy():
    from starlette.requests import Request

    def _req(headers, peer):
        return Request(
            {
                "type": "http",
                "scheme": "http",
                "path": "/",
                "server": ("localhost", 80),
                "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
                "client": (peer, 1),
            }
        )

    assert is_https_request(_req({"X-Forwarded-Proto": "https"}, "9.9.9.9")) is False
    assert is_https_request(_req({"X-Forwarded-Proto": "https"}, "127.0.0.1")) is True
    assert is_https_request(_req({"X-Forwarded-Proto": "http"}, "127.0.0.1")) is False
