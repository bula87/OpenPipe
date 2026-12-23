"""SSRF-hardened outbound HTTP client with DNS-pinning transport.

`validate_outbound_url()` alone validates DNS and then lets httpx re-resolve the hostname
when connecting, which is vulnerable to DNS-rebinding TOCTOU. `SafeOutboundTransport`
resolves and validates the target once per request and then connects to the validated
IP address while keeping the original Host/SNI for TLS certificate verification.
Redirects are disabled at the client level.
"""
from __future__ import annotations

import ssl
from typing import Any, Dict, Optional, Tuple

import httpcore
import httpx
from httpcore._backends.anyio import AnyIOBackend

from app.core.security import resolve_validated_target


class _PinnedNetworkBackend(httpcore.AsyncNetworkBackend):
    """Connects every TCP socket to a pre-validated IP instead of re-resolving DNS."""

    def __init__(self, pinned_ip: str) -> None:
        self._pinned_ip = pinned_ip
        self._inner = AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        return await self._inner.connect_tcp(
            self._pinned_ip,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(self, path: str, timeout: float | None = None, socket_options: Any = None) -> httpcore.AsyncNetworkStream:
        return await self._inner.connect_unix_socket(path, timeout=timeout, socket_options=socket_options)

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _CoreAsyncStream(httpx.AsyncByteStream):
    def __init__(self, inner: Any) -> None:
        self._inner = inner

    async def __aiter__(self):
        async for chunk in self._inner:
            yield chunk

    async def aclose(self) -> None:
        aclose = getattr(self._inner, "aclose", None)
        if aclose is not None:
            await aclose()
            return
        close = getattr(self._inner, "close", None)
        if close is not None:
            close()


class SafeOutboundTransport(httpx.AsyncBaseTransport):
    """httpx transport that validates + pins the destination IP on every request."""

    def __init__(self, *, allow_private: Optional[bool] = None, max_connections: int = 20) -> None:
        self._allow_private = allow_private
        self._max_connections = max_connections
        self._pools: Dict[Tuple[str, str, Optional[int], str], httpcore.AsyncConnectionPool] = {}
        self._ssl_context = httpx.create_ssl_context()

    def _get_pool(self, request: httpx.Request, pinned_ip: str) -> httpcore.AsyncConnectionPool:
        key = (request.url.scheme, request.url.host, request.url.port, pinned_ip)
        pool = self._pools.get(key)
        if pool is None:
            pool = httpcore.AsyncConnectionPool(
                ssl_context=self._ssl_context,
                max_connections=self._max_connections,
                max_keepalive_connections=min(10, self._max_connections),
                keepalive_expiry=120.0,
                network_backend=_PinnedNetworkBackend(pinned_ip),
            )
            self._pools[key] = pool
        return pool

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        _, pinned_ip = resolve_validated_target(str(request.url), allow_private=self._allow_private)
        pool = self._get_pool(request, pinned_ip)
        core_req = httpcore.Request(
            method=request.method,
            url=httpcore.URL(
                scheme=request.url.raw_scheme,
                host=request.url.raw_host,
                port=request.url.port,
                target=request.url.raw_path,
            ),
            headers=request.headers.raw,
            content=request.stream,
            extensions=request.extensions,
        )
        try:
            resp = await pool.handle_async_request(core_req)
        except httpcore.TimeoutException as exc:
            raise httpx.TimeoutException(str(exc), request=request) from exc
        except httpcore.ConnectError as exc:
            raise httpx.ConnectError(str(exc), request=request) from exc
        except httpcore.NetworkError as exc:
            raise httpx.NetworkError(str(exc), request=request) from exc
        except httpcore.UnsupportedProtocol as exc:
            raise httpx.UnsupportedProtocol(str(exc), request=request) from exc
        except httpcore.ProxyError as exc:
            raise httpx.ProxyError(str(exc), request=request) from exc
        except httpcore.ProtocolError as exc:
            raise httpx.RemoteProtocolError(str(exc), request=request) from exc
        except httpcore.HTTPError as exc:
            raise httpx.HTTPError(str(exc), request=request) from exc
        return httpx.Response(
            status_code=resp.status,
            headers=resp.headers,
            stream=_CoreAsyncStream(resp.stream),
            extensions=resp.extensions,
            request=request,
        )

    async def aclose(self) -> None:
        for pool in list(self._pools.values()):
            try:
                await pool.aclose()
            except Exception:
                pass
        self._pools.clear()


def make_safe_async_client(
    *,
    timeout: Optional[httpx.Timeout] = None,
    max_connections: int = 20,
    allow_private: Optional[bool] = None,
    headers: Optional[Dict[str, str]] = None,
    limits: Optional[httpx.Limits] = None,
) -> httpx.AsyncClient:
    """Build an `httpx.AsyncClient` that validates+pins DNS and never follows redirects.

    Uses `httpx.AsyncClient(...)` with a custom transport, so tests that monkeypatch
    `httpx.AsyncClient` continue to intercept outbound calls.
    """
    transport = SafeOutboundTransport(allow_private=allow_private, max_connections=max_connections)
    kwargs: Dict[str, Any] = {
        "timeout": timeout if timeout is not None else httpx.Timeout(20.0),
        "follow_redirects": False,
        "transport": transport,
    }
    if headers:
        kwargs["headers"] = headers
    if limits is not None:
        kwargs["limits"] = limits
    return httpx.AsyncClient(**kwargs)


def create_ssl_context() -> ssl.SSLContext:
    return httpx.create_ssl_context()
