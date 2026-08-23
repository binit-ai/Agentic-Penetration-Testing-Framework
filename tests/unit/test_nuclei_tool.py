import importlib
import json

import pytest
from pydantic import ValidationError

from pentestdag.core.context import ExecutionContext
from pentestdag.tools import nuclei_tool
from pentestdag.tools.base import ToolErrorCategory, call_tool
from pentestdag.tools.nuclei_tool import MAX_FINDINGS, NucleiScanParams
from pentestdag.tools.sandbox import ProcessResult


class _AllowAll:
    def is_in_scope(self, host: str) -> bool:
        return True


@pytest.fixture(autouse=True)
def _ensure_registered():
    importlib.reload(nuclei_tool)
    yield


def _mock(monkeypatch, result: ProcessResult, capture: dict | None = None):
    async def fake(image, argv, *, timeout=None, network=None, extra_docker_args=None):
        if capture is not None:
            capture["argv"] = argv
        return result

    monkeypatch.setattr(nuclei_tool, "run_in_docker", fake)


@pytest.mark.asyncio
async def test_findings_parsed_from_jsonl(monkeypatch) -> None:
    lines = "\n".join(json.dumps({"template-id": f"t{i}"}) for i in range(3))
    capture = {}
    _mock(monkeypatch, ProcessResult(returncode=0, stdout=lines, stderr=""), capture)
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("nuclei_scan", context, {"url": "https://example.com"})

    assert result.ok
    assert len(result.output["findings"]) == 3
    assert result.output["findings"][0]["template-id"] == "t0"
    assert "-tags" in capture["argv"]


@pytest.mark.asyncio
async def test_malformed_json_line_is_skipped_not_fatal(monkeypatch) -> None:
    stdout = "not json\n" + json.dumps({"template-id": "ok"})
    _mock(monkeypatch, ProcessResult(returncode=0, stdout=stdout, stderr=""))
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("nuclei_scan", context, {"url": "https://example.com"})

    assert result.ok
    assert result.output["findings"] == [{"template-id": "ok"}]


@pytest.mark.asyncio
async def test_findings_capped_at_max(monkeypatch) -> None:
    lines = "\n".join(json.dumps({"template-id": f"t{i}"}) for i in range(MAX_FINDINGS + 5))
    _mock(monkeypatch, ProcessResult(returncode=0, stdout=lines, stderr=""))
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("nuclei_scan", context, {"url": "https://example.com"})

    assert len(result.output["findings"]) == MAX_FINDINGS


@pytest.mark.asyncio
async def test_severity_flag_included_when_set(monkeypatch) -> None:
    capture = {}
    _mock(monkeypatch, ProcessResult(returncode=0, stdout="", stderr=""), capture)
    context = ExecutionContext(scope=_AllowAll())

    await call_tool("nuclei_scan", context, {"url": "https://example.com", "severity": "high"})

    assert "-severity" in capture["argv"]
    assert "high" in capture["argv"]


@pytest.mark.asyncio
async def test_severity_flag_omitted_when_not_set(monkeypatch) -> None:
    capture = {}
    _mock(monkeypatch, ProcessResult(returncode=0, stdout="", stderr=""), capture)
    context = ExecutionContext(scope=_AllowAll())

    await call_tool("nuclei_scan", context, {"url": "https://example.com"})

    assert "-severity" not in capture["argv"]


@pytest.mark.asyncio
async def test_nonzero_exit_is_target_error(monkeypatch) -> None:
    _mock(monkeypatch, ProcessResult(returncode=1, stdout="", stderr="boom"))
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("nuclei_scan", context, {"url": "https://example.com"})
    assert not result.ok
    assert result.error_category == ToolErrorCategory.TARGET_ERROR


@pytest.mark.asyncio
async def test_is_scope_checked() -> None:
    context = ExecutionContext(scope=None)
    result = await call_tool("nuclei_scan", context, {"url": "https://example.com"})
    assert not result.ok
    assert result.error_category == ToolErrorCategory.OUT_OF_SCOPE


def test_too_many_tags_rejected() -> None:
    with pytest.raises(ValidationError):
        NucleiScanParams(url="https://x", tags=["cve", "misconfig", "exposure", "tech"])


def test_empty_tags_rejected() -> None:
    with pytest.raises(ValidationError):
        NucleiScanParams(url="https://x", tags=[])
