import pytest

from pentestdag.core.node_base import BaseNode, NodeResult, NodeStatus
from pentestdag.core.playbook import NodeSpec


class FakeNode(BaseNode):
    """Minimal concrete BaseNode used across unit tests (dag/engine tests
    reuse this rather than each defining their own)."""

    def __init__(self, spec: NodeSpec, result: NodeResult | None = None) -> None:
        super().__init__(spec)
        self._result = result or NodeResult(status=NodeStatus.COMPLETED, summary="ok")

    async def run(self, context) -> NodeResult:  # noqa: ANN001 - context untyped in tests
        return self._result


def _spec(node_id: str = "n1") -> NodeSpec:
    return NodeSpec(id=node_id, type="fake")


@pytest.mark.asyncio
async def test_fake_node_returns_its_configured_result() -> None:
    result = NodeResult(status=NodeStatus.COMPLETED, summary="done", findings=[{"x": 1}])
    node = FakeNode(_spec(), result=result)
    got = await node.run(context=None)
    assert got is result
    assert got.status is NodeStatus.COMPLETED
    assert got.findings == [{"x": 1}]


@pytest.mark.asyncio
async def test_fake_node_default_result_is_completed() -> None:
    node = FakeNode(_spec())
    got = await node.run(context=None)
    assert got.status is NodeStatus.COMPLETED
    assert got.error is None


def test_node_result_defaults() -> None:
    result = NodeResult(status=NodeStatus.PENDING)
    assert result.summary == ""
    assert result.findings == []
    assert result.artifacts == {}
    assert result.error is None


def test_base_node_cannot_be_instantiated_directly() -> None:
    with pytest.raises(TypeError):
        BaseNode(_spec())  # type: ignore[abstract]


def test_node_status_values() -> None:
    assert {s.value for s in NodeStatus} == {
        "pending",
        "running",
        "completed",
        "failed",
        "skipped",
    }
