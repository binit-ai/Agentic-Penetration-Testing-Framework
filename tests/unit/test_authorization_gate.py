import pytest

from pentestdag.core.context import ExecutionContext
from pentestdag.core.node_base import NodeStatus
from pentestdag.core.playbook import NodeSpec
from pentestdag.core.scope import AuthorizationScope
from pentestdag.nodes.authorization_gate import AuthorizationGateNode


def _spec() -> NodeSpec:
    return NodeSpec(id="authorization_gate", type="authorization_gate", active=False, on_failure="halt")


@pytest.mark.asyncio
async def test_fails_when_no_scope_configured() -> None:
    context = ExecutionContext(scope=None)
    node = AuthorizationGateNode(_spec())
    result = await node.run(context)
    assert result.status == NodeStatus.FAILED
    assert "AuthorizationScope" in result.error


@pytest.mark.asyncio
async def test_fails_when_scope_is_not_an_authorization_scope() -> None:
    class _DuckTypedScope:
        def is_in_scope(self, host: str) -> bool:
            return True

    context = ExecutionContext(scope=_DuckTypedScope())
    node = AuthorizationGateNode(_spec())
    result = await node.run(context)
    # tools/base.py duck-types scope, but the gate itself requires the real
    # AuthorizationScope type, since it needs authorized_by/targets to report.
    assert result.status == NodeStatus.FAILED


@pytest.mark.asyncio
async def test_completes_with_real_scope() -> None:
    scope = AuthorizationScope.for_single_host("example.com", authorized_by="alice")
    context = ExecutionContext(scope=scope)
    node = AuthorizationGateNode(_spec())
    result = await node.run(context)

    assert result.status == NodeStatus.COMPLETED
    assert "alice" in result.summary
    assert "example.com" in result.summary
    assert result.artifacts["authorized_targets"] == ["example.com"]
