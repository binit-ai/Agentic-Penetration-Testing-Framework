import importlib

import pytest
from pydantic import ValidationError

from pentestdag.core.context import ExecutionContext
from pentestdag.tools import python_sandbox_tool
from pentestdag.tools.base import ToolErrorCategory, call_tool
from pentestdag.tools.python_sandbox_tool import PythonSandboxParams
from pentestdag.tools.sandbox import ProcessResult


class _AllowAll:
    def is_in_scope(self, host: str) -> bool:
        return True


@pytest.fixture(autouse=True)
def _ensure_registered():
    importlib.reload(python_sandbox_tool)
    yield


def _mock(monkeypatch, result: ProcessResult, capture: dict | None = None):
    async def fake(image, argv, *, timeout=None, network=None, extra_docker_args=None):
        if capture is not None:
            capture["image"] = image
            capture["argv"] = argv
            capture["extra_docker_args"] = extra_docker_args
        return result

    monkeypatch.setattr(python_sandbox_tool, "run_in_docker", fake)


@pytest.mark.asyncio
async def test_successful_script_returns_stdout(monkeypatch) -> None:
    capture = {}
    _mock(monkeypatch, ProcessResult(returncode=0, stdout="it worked\n", stderr=""), capture)
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool(
        "python_sandbox", context, {"expected_host": "example.com", "script": "print('it worked')"}
    )

    assert result.ok
    assert result.output["stdout"] == "it worked\n"
    assert capture["argv"] == ["python3", "-c", "print('it worked')"]
    assert capture["image"] == python_sandbox_tool.PYTHON_IMAGE
    assert "--read-only" in capture["extra_docker_args"]
    assert "--cap-drop=ALL" in capture["extra_docker_args"]


@pytest.mark.asyncio
async def test_nonzero_exit_is_target_error(monkeypatch) -> None:
    _mock(monkeypatch, ProcessResult(returncode=1, stdout="", stderr="Traceback: boom"))
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("python_sandbox", context, {"expected_host": "example.com", "script": "raise Exception('boom')"})

    assert not result.ok
    assert result.error_category == ToolErrorCategory.TARGET_ERROR
    assert "boom" in result.error


@pytest.mark.asyncio
async def test_timeout_is_reported(monkeypatch) -> None:
    _mock(monkeypatch, ProcessResult(returncode=-1, stdout="", stderr="", timed_out=True))
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("python_sandbox", context, {"expected_host": "example.com", "script": "import time; time.sleep(999)"})

    assert not result.ok
    assert result.error_category == ToolErrorCategory.TIMEOUT


@pytest.mark.asyncio
async def test_output_is_truncated(monkeypatch) -> None:
    long_output = "x" * 10000
    _mock(monkeypatch, ProcessResult(returncode=0, stdout=long_output, stderr=""))
    context = ExecutionContext(scope=_AllowAll())

    result = await call_tool("python_sandbox", context, {"expected_host": "example.com", "script": "print('x' * 10000)"})

    assert len(result.output["stdout"]) == python_sandbox_tool.MAX_OUTPUT_CHARS


@pytest.mark.asyncio
async def test_is_scope_checked_against_expected_host() -> None:
    context = ExecutionContext(scope=None)  # fails closed
    result = await call_tool("python_sandbox", context, {"expected_host": "example.com", "script": "print(1)"})
    assert not result.ok
    assert result.error_category == ToolErrorCategory.OUT_OF_SCOPE


def test_expected_host_used_as_target_host() -> None:
    params = PythonSandboxParams(expected_host="example.com", script="print(1)")
    assert params.target_host() == "example.com"


def test_empty_script_rejected() -> None:
    with pytest.raises(ValidationError):
        PythonSandboxParams(expected_host="example.com", script="")


def test_oversized_script_rejected() -> None:
    with pytest.raises(ValidationError):
        PythonSandboxParams(expected_host="example.com", script="x" * (python_sandbox_tool.MAX_SCRIPT_CHARS + 1))
