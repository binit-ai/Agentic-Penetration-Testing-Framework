import pytest

from pentestdag.core import registry
from pentestdag.core.dag import ExecutionDAG
from pentestdag.core.errors import PlaybookValidationError
from pentestdag.core.playbook import RESERVED_NODE_ID, Playbook
from tests.unit.test_node_base import FakeNode


@pytest.fixture(autouse=True)
def _fake_registered():
    registry._reset_for_tests()
    registry.register_node("fake")(FakeNode)
    # Gate injection resolves the authorization_gate node type via the
    # registry too; FakeNode stands in for the real AuthorizationGateNode
    # here since these tests only assert graph structure, not behavior.
    registry.register_node(RESERVED_NODE_ID)(FakeNode)
    yield
    registry._reset_for_tests()


def _playbook(nodes: list[dict]) -> Playbook:
    return Playbook.model_validate({"name": "test", "nodes": nodes})


def test_simple_chain_generations() -> None:
    pb = _playbook(
        [
            {"id": "a", "type": "fake", "active": False},
            {"id": "b", "type": "fake", "depends_on": ["a"], "active": False},
            {"id": "c", "type": "fake", "depends_on": ["b"], "active": False},
        ]
    )
    dag = ExecutionDAG(pb, inject_gate=False)
    assert dag.generations() == [["a"], ["b"], ["c"]]


def test_diamond_branch_generations() -> None:
    pb = _playbook(
        [
            {"id": "a", "type": "fake", "active": False},
            {"id": "b1", "type": "fake", "depends_on": ["a"], "active": False},
            {"id": "b2", "type": "fake", "depends_on": ["a"], "active": False},
            {"id": "c", "type": "fake", "depends_on": ["b1", "b2"], "active": False},
        ]
    )
    dag = ExecutionDAG(pb, inject_gate=False)
    generations = dag.generations()
    assert generations[0] == ["a"]
    assert set(generations[1]) == {"b1", "b2"}
    assert generations[2] == ["c"]


def test_independent_nodes_share_a_generation() -> None:
    pb = _playbook(
        [
            {"id": "a", "type": "fake", "active": False},
            {"id": "b", "type": "fake", "active": False},
        ]
    )
    dag = ExecutionDAG(pb, inject_gate=False)
    assert len(dag.generations()) == 1
    assert set(dag.generations()[0]) == {"a", "b"}


def test_cycle_raises_playbook_validation_error() -> None:
    # depends_on validation in Playbook only checks against declared ids, so
    # a cycle like a->b->a is structurally valid YAML-wise but must be
    # rejected once we look at edges as a graph.
    pb = _playbook(
        [
            {"id": "a", "type": "fake", "depends_on": ["b"], "active": False},
            {"id": "b", "type": "fake", "depends_on": ["a"], "active": False},
        ]
    )
    with pytest.raises(PlaybookValidationError, match="cycle"):
        ExecutionDAG(pb, inject_gate=False)


def test_unknown_node_type_raises() -> None:
    pb = _playbook([{"id": "a", "type": "not_registered", "active": False}])
    with pytest.raises(PlaybookValidationError, match="unknown node type"):
        ExecutionDAG(pb, inject_gate=False)


def test_gate_injected_ahead_of_active_nodes() -> None:
    pb = _playbook(
        [
            {"id": "recon", "type": "fake", "active": True},
        ]
    )
    dag = ExecutionDAG(pb, inject_gate=True)
    assert dag.predecessors("recon") == [RESERVED_NODE_ID]
    assert dag.generations()[0] == [RESERVED_NODE_ID]


def test_gate_gets_a_real_hard_coded_spec() -> None:
    pb = _playbook([{"id": "recon", "type": "fake", "active": True}])
    dag = ExecutionDAG(pb, inject_gate=True)
    gate_spec = dag.spec_for(RESERVED_NODE_ID)
    assert gate_spec is not None
    assert gate_spec.type == RESERVED_NODE_ID
    assert gate_spec.on_failure == "halt"
    assert gate_spec.active is False


def test_gate_not_injected_for_passive_only_playbook() -> None:
    pb = _playbook([{"id": "whois", "type": "fake", "active": False}])
    dag = ExecutionDAG(pb, inject_gate=True)
    assert RESERVED_NODE_ID not in dag.node_ids()


def test_gate_does_not_gate_passive_nodes() -> None:
    pb = _playbook(
        [
            {"id": "whois", "type": "fake", "active": False},
            {"id": "recon", "type": "fake", "active": True},
        ]
    )
    dag = ExecutionDAG(pb, inject_gate=True)
    assert dag.predecessors("whois") == []
    assert dag.predecessors("recon") == [RESERVED_NODE_ID]


def test_inject_gate_false_omits_gate_entirely() -> None:
    pb = _playbook([{"id": "recon", "type": "fake", "active": True}])
    dag = ExecutionDAG(pb, inject_gate=False)
    assert RESERVED_NODE_ID not in dag.node_ids()
    assert dag.predecessors("recon") == []


def test_spec_for_returns_none_for_unknown_node_id() -> None:
    pb = _playbook([{"id": "recon", "type": "fake", "active": True}])
    dag = ExecutionDAG(pb, inject_gate=True)
    assert dag.spec_for("nope") is None
    assert dag.spec_for("recon") is not None
    assert dag.spec_for("recon").id == "recon"


def test_node_ids_includes_all_playbook_nodes() -> None:
    pb = _playbook(
        [
            {"id": "a", "type": "fake", "active": False},
            {"id": "b", "type": "fake", "depends_on": ["a"], "active": False},
        ]
    )
    dag = ExecutionDAG(pb, inject_gate=False)
    assert set(dag.node_ids()) == {"a", "b"}
