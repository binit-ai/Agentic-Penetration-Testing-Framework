import importlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from pentestdag.core.context import ExecutionContext
from pentestdag.tools import content_discovery_tool
from pentestdag.tools.base import ToolErrorCategory, call_tool
from pentestdag.tools.content_discovery_tool import _WORDLISTS, ContentDiscoveryParams, Wordlist
from pentestdag.tools.sandbox import ProcessResult


class _AllowAll:
    def is_in_scope(self, host: str) -> bool:
        return True


@pytest.fixture(autouse=True)
def _ensure_registered():
    importlib.reload(content_discovery_tool)
    yield


@pytest.mark.asyncio
async def test_matched_paths_parsed_and_wordlist_mounted(monkeypatch) -> None:
    capture = {}

    async def fake(image, argv, *, timeout=None, network=None, extra_docker_args=None):
        capture["argv"] = argv
        # -v <host_path>:/wordlist.txt:ro
        host_path = extra_docker_args[1].split(":")[0]
        assert Path(host_path).exists()
        assert Path(host_path).read_text().strip()
        capture["host_path"] = host_path
        return ProcessResult(returncode=0, stdout="admin\nlogin\n\n", stderr="")

    monkeypatch.setattr(content_discovery_tool, "run_in_docker", fake)
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("content_discovery", context, {"url": "https://example.com/"})

    assert result.ok
    assert result.output["matched_paths"] == ["admin", "login"]
    assert capture["argv"][:3] == ["ffuf", "-u", "https://example.com/FUZZ"]
    # The wordlist temp file must be cleaned up after the call.
    assert not Path(capture["host_path"]).exists()


@pytest.mark.asyncio
async def test_extensions_appended_to_argv(monkeypatch) -> None:
    capture = {}

    async def fake(image, argv, *, timeout=None, network=None, extra_docker_args=None):
        capture["argv"] = argv
        return ProcessResult(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(content_discovery_tool, "run_in_docker", fake)
    context = ExecutionContext(scope=_AllowAll())

    await call_tool("content_discovery", context, {"url": "https://example.com", "extensions": ["php", "html"]})

    assert "-e" in capture["argv"]
    assert ".php,.html" in capture["argv"]


@pytest.mark.asyncio
async def test_nonzero_exit_is_target_error(monkeypatch) -> None:
    async def fake(image, argv, *, timeout=None, network=None, extra_docker_args=None):
        return ProcessResult(returncode=1, stdout="", stderr="boom")

    monkeypatch.setattr(content_discovery_tool, "run_in_docker", fake)
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("content_discovery", context, {"url": "https://example.com"})
    assert not result.ok
    assert result.error_category == ToolErrorCategory.TARGET_ERROR


@pytest.mark.asyncio
async def test_timeout_is_reported(monkeypatch) -> None:
    async def fake(image, argv, *, timeout=None, network=None, extra_docker_args=None):
        return ProcessResult(returncode=-1, stdout="", stderr="", timed_out=True)

    monkeypatch.setattr(content_discovery_tool, "run_in_docker", fake)
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("content_discovery", context, {"url": "https://example.com"})
    assert not result.ok
    assert result.error_category == ToolErrorCategory.TIMEOUT


@pytest.mark.asyncio
async def test_is_scope_checked() -> None:
    context = ExecutionContext(scope=None)
    result = await call_tool("content_discovery", context, {"url": "https://example.com"})
    assert not result.ok
    assert result.error_category == ToolErrorCategory.OUT_OF_SCOPE


def test_too_many_extensions_rejected() -> None:
    with pytest.raises(ValidationError):
        ContentDiscoveryParams(url="https://x", extensions=["a", "b", "c", "d", "e", "f"])


def test_invalid_extension_rejected() -> None:
    with pytest.raises(ValidationError):
        ContentDiscoveryParams(url="https://x", extensions=["../etc"])


def test_wordlist_tiers_grow() -> None:
    assert len(_WORDLISTS[Wordlist.COMMON]) < len(_WORDLISTS[Wordlist.SMALL]) < len(_WORDLISTS[Wordlist.MEDIUM])
