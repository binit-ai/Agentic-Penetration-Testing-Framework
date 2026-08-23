import pytest

from pentestdag.core.context import ExecutionContext
from pentestdag.tools import base as tools_base
from pentestdag.tools.base import ToolErrorCategory, ToolParams, ToolResult, call_tool, register_tool


class _EchoParams(ToolParams):
    host: str = "example.com"
    value: str = "hi"

    def target_host(self) -> str | None:
        return self.host


class _NoNetworkParams(ToolParams):
    value: str = "hi"


class _AllowAll:
    def is_in_scope(self, host: str) -> bool:
        return True


class _DenyAll:
    def is_in_scope(self, host: str) -> bool:
        return False


@pytest.fixture(autouse=True)
def _clean_tools():
    tools_base._reset_for_tests()
    yield
    tools_base._reset_for_tests()


def _register_echo():
    async def _echo(context, params: _EchoParams) -> ToolResult:
        return ToolResult(ok=True, output=params.value)

    register_tool("echo", description="echoes value", params_model=_EchoParams)(_echo)


def _register_no_network():
    async def _noop(context, params: _NoNetworkParams) -> ToolResult:
        return ToolResult(ok=True, output=params.value)

    register_tool("noop", description="no network", params_model=_NoNetworkParams, touches_network=False)(_noop)


@pytest.mark.asyncio
async def test_call_tool_succeeds_when_in_scope() -> None:
    _register_echo()
    context = ExecutionContext(scope=_AllowAll())
    result = await call_tool("echo", context, {"host": "example.com", "value": "hello"})
    assert result.ok
    assert result.output == "hello"


@pytest.mark.asyncio
async def test_call_tool_fails_closed_with_no_scope() -> None:
    _register_echo()
    context = ExecutionContext(scope=None)
    result = await call_tool("echo", context, {"host": "example.com"})
    assert not result.ok
    assert result.error_category == ToolErrorCategory.OUT_OF_SCOPE


@pytest.mark.asyncio
async def test_call_tool_refuses_out_of_scope_host() -> None:
    _register_echo()
    context = ExecutionContext(scope=_DenyAll())
    result = await call_tool("echo", context, {"host": "evil.example.com"})
    assert not result.ok
    assert result.error_category == ToolErrorCategory.OUT_OF_SCOPE


@pytest.mark.asyncio
async def test_call_tool_validation_error_on_bad_params() -> None:
    _register_echo()
    context = ExecutionContext(scope=_AllowAll())
    result = await call_tool("echo", context, {"host": 123})  # wrong type
    assert not result.ok
    assert result.error_category == ToolErrorCategory.VALIDATION_ERROR


@pytest.mark.asyncio
async def test_call_tool_skips_scope_check_when_touches_network_false() -> None:
    _register_no_network()
    context = ExecutionContext(scope=None)  # would fail-closed if scope were checked
    result = await call_tool("noop", context, {"value": "x"})
    assert result.ok
    assert result.output == "x"


@pytest.mark.asyncio
async def test_network_tool_without_target_host_is_validation_error() -> None:
    async def _bad(context, params: ToolParams) -> ToolResult:
        return ToolResult(ok=True)

    register_tool("bad", description="no target_host override", params_model=ToolParams)(_bad)
    context = ExecutionContext(scope=_AllowAll())
    result = await call_tool("bad", context, {})
    assert not result.ok
    assert result.error_category == ToolErrorCategory.VALIDATION_ERROR


def test_get_tool_unknown_raises_key_error() -> None:
    with pytest.raises(KeyError):
        tools_base.get_tool("does_not_exist")


def test_known_tools_reflects_registrations() -> None:
    _register_echo()
    assert tools_base.known_tools() == {"echo"}
