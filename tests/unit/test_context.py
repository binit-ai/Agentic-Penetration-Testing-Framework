from pentestdag.core import registry
from pentestdag.core.context import ExecutionContext
from pentestdag.core.dag import ExecutionDAG
from pentestdag.core.node_base import NodeResult, NodeStatus
from pentestdag.core.playbook import Playbook
from tests.unit.test_node_base import FakeNode


def _playbook_chain() -> Playbook:
    return Playbook.model_validate(
        {
            "name": "chain",
            "nodes": [
                {"id": "a", "type": "fake", "active": False},
                {"id": "b", "type": "fake", "depends_on": ["a"], "active": False},
            ],
        }
    )


def test_record_result_populates_findings_and_artifacts() -> None:
    ctx = ExecutionContext()
    result = NodeResult(
        status=NodeStatus.COMPLETED,
        findings=[{"title": "f1"}],
        artifacts={"raw": "data"},
    )
    ctx.record_result("a", result)
    assert ctx.node_results["a"] is result
    assert ctx.findings == [{"title": "f1"}]
    assert ctx.artifacts == {"a": {"raw": "data"}}


def test_record_result_without_artifacts_does_not_add_empty_entry() -> None:
    ctx = ExecutionContext()
    ctx.record_result("a", NodeResult(status=NodeStatus.COMPLETED))
    assert ctx.artifacts == {}


def test_record_result_accumulates_findings_across_nodes() -> None:
    ctx = ExecutionContext()
    ctx.record_result("a", NodeResult(status=NodeStatus.COMPLETED, findings=[{"id": 1}]))
    ctx.record_result("b", NodeResult(status=NodeStatus.COMPLETED, findings=[{"id": 2}]))
    assert ctx.findings == [{"id": 1}, {"id": 2}]


def test_upstream_results_returns_only_direct_predecessors_with_results() -> None:
    registry._reset_for_tests()
    registry.register_node("fake")(FakeNode)
    try:
        dag = ExecutionDAG(_playbook_chain(), inject_gate=False)
        ctx = ExecutionContext()
        a_result = NodeResult(status=NodeStatus.COMPLETED, summary="a done")
        ctx.record_result("a", a_result)

        upstream = ctx.upstream_results("b", dag)
        assert upstream == {"a": a_result}
    finally:
        registry._reset_for_tests()


def test_upstream_results_omits_predecessor_with_no_result_yet() -> None:
    registry._reset_for_tests()
    registry.register_node("fake")(FakeNode)
    try:
        dag = ExecutionDAG(_playbook_chain(), inject_gate=False)
        ctx = ExecutionContext()
        assert ctx.upstream_results("b", dag) == {}
    finally:
        registry._reset_for_tests()
