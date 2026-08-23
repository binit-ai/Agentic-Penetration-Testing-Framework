import importlib

import httpx
import pytest

from pentestdag.core.context import ExecutionContext
from pentestdag.tools import http_tool
from pentestdag.tools.base import ToolErrorCategory, call_tool


class _AllowAll:
    def is_in_scope(self, host: str) -> bool:
        return True


@pytest.fixture(autouse=True)
def _ensure_http_tool_registered():
    # Other test modules' fixtures reset the global tool registry; since
    # @register_tool only runs once at import time, reload here so
    # "http_request" is always registered regardless of test order.
    importlib.reload(http_tool)
    yield


def _mock_client_factory(handler):
    def _make_client(timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=timeout)

    return _make_client


@pytest.mark.asyncio
async def test_http_request_returns_status_and_headers(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"X-Test": "yes"}, text="hello world")

    monkeypatch.setattr(http_tool, "_make_client", _mock_client_factory(handler))
    context = ExecutionContext(scope=_AllowAll())
    result = await call_tool("http_request", context, {"url": "https://example.com/"})

    assert result.ok
    assert result.output["status_code"] == 200
    assert result.output["headers"]["x-test"] == "yes"
    assert result.output["body"] == "hello world"
    assert result.output["body_truncated"] is False


@pytest.mark.asyncio
async def test_http_request_truncates_long_body(monkeypatch) -> None:
    long_body = "x" * 5000

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=long_body)

    monkeypatch.setattr(http_tool, "_make_client", _mock_client_factory(handler))
    context = ExecutionContext(scope=_AllowAll())
    result = await call_tool("http_request", context, {"url": "https://example.com/"})

    assert result.ok
    assert len(result.output["body"]) == 4000
    assert result.output["body_truncated"] is True


@pytest.mark.asyncio
async def test_http_request_does_not_follow_redirects(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example.com/"})

    monkeypatch.setattr(http_tool, "_make_client", _mock_client_factory(handler))
    context = ExecutionContext(scope=_AllowAll())
    result = await call_tool("http_request", context, {"url": "https://example.com/"})

    assert result.ok
    assert result.output["status_code"] == 302
    assert result.output["headers"]["location"] == "https://evil.example.com/"


@pytest.mark.asyncio
async def test_http_request_timeout_is_reported(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out", request=request)

    monkeypatch.setattr(http_tool, "_make_client", _mock_client_factory(handler))
    context = ExecutionContext(scope=_AllowAll())
    result = await call_tool("http_request", context, {"url": "https://example.com/"})

    assert not result.ok
    assert result.error_category == ToolErrorCategory.TIMEOUT


@pytest.mark.asyncio
async def test_http_request_connection_error_is_reported(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    monkeypatch.setattr(http_tool, "_make_client", _mock_client_factory(handler))
    context = ExecutionContext(scope=_AllowAll())
    result = await call_tool("http_request", context, {"url": "https://example.com/"})

    assert not result.ok
    assert result.error_category == ToolErrorCategory.CONNECTION_ERROR


@pytest.mark.asyncio
async def test_http_request_is_scope_checked() -> None:
    # No monkeypatch of _make_client: if scope-checking is bypassed this
    # would attempt a real network call and fail differently than expected.
    context = ExecutionContext(scope=None)
    result = await call_tool("http_request", context, {"url": "https://example.com/"})
    assert not result.ok
    assert result.error_category == ToolErrorCategory.OUT_OF_SCOPE
