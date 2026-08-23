import importlib

import pytest
from pydantic import ValidationError

from pentestdag.core.context import ExecutionContext
from pentestdag.tools import port_scan_tool
from pentestdag.tools.base import ToolErrorCategory, call_tool
from pentestdag.tools.port_scan_tool import PortScanParams
from pentestdag.tools.sandbox import ProcessResult


class _AllowAll:
    def is_in_scope(self, host: str) -> bool:
        return True


@pytest.fixture(autouse=True)
def _ensure_registered():
    # See test_http_tool.py: other test modules reset the global tool
    # registry, and @register_tool only runs once at import time.
    importlib.reload(port_scan_tool)
    yield


def _mock(monkeypatch, result: ProcessResult, capture: dict | None = None):
    async def fake(image, argv, *, timeout=None, network=None, extra_docker_args=None):
        if capture is not None:
            capture["image"] = image
            capture["argv"] = argv
        return result

    monkeypatch.setattr(port_scan_tool, "run_in_docker", fake)


@pytest.mark.asyncio
async def test_successful_scan_returns_report(monkeypatch) -> None:
    capture = {}
    _mock(monkeypatch, ProcessResult(returncode=0, stdout="80/tcp open", stderr=""), capture)
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("port_scan", context, {"host": "example.com", "ports": "80"})

    assert result.ok
    assert "80/tcp open" in result.output["report"]
    assert capture["argv"] == ["nmap", "-sT", "-Pn", "-p", "80", "example.com"]
    assert capture["image"] == port_scan_tool.NMAP_IMAGE


@pytest.mark.asyncio
async def test_service_version_scan_type_uses_sV(monkeypatch) -> None:
    capture = {}
    _mock(monkeypatch, ProcessResult(returncode=0, stdout="", stderr=""), capture)
    context = ExecutionContext(scope=_AllowAll())

    await call_tool("port_scan", context, {"host": "example.com", "scan_type": "service_version"})

    assert "-sV" in capture["argv"]
    assert "-sT" not in capture["argv"]


@pytest.mark.asyncio
async def test_nonzero_exit_is_target_error(monkeypatch) -> None:
    _mock(monkeypatch, ProcessResult(returncode=1, stdout="", stderr="some error"))
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("port_scan", context, {"host": "example.com"})

    assert not result.ok
    assert result.error_category == ToolErrorCategory.TARGET_ERROR


@pytest.mark.asyncio
async def test_timeout_is_reported(monkeypatch) -> None:
    _mock(monkeypatch, ProcessResult(returncode=-1, stdout="", stderr="", timed_out=True))
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("port_scan", context, {"host": "example.com"})

    assert not result.ok
    assert result.error_category == ToolErrorCategory.TIMEOUT


@pytest.mark.asyncio
async def test_is_scope_checked() -> None:
    context = ExecutionContext(scope=None)
    result = await call_tool("port_scan", context, {"host": "example.com"})
    assert not result.ok
    assert result.error_category == ToolErrorCategory.OUT_OF_SCOPE


def test_rejects_non_numeric_port_segment() -> None:
    with pytest.raises(ValidationError):
        PortScanParams(host="x", ports="abc")


def test_rejects_out_of_range_port() -> None:
    with pytest.raises(ValidationError):
        PortScanParams(host="x", ports="70000")


def test_rejects_backwards_range() -> None:
    with pytest.raises(ValidationError):
        PortScanParams(host="x", ports="100-50")


def test_caps_total_port_count() -> None:
    with pytest.raises(ValidationError):
        PortScanParams(host="x", ports="1-2000")


def test_accepts_comma_separated_ports() -> None:
    params = PortScanParams(host="x", ports="80,443,8080")
    assert params.ports == "80,443,8080"
