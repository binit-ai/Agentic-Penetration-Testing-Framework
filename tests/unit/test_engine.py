import asyncio
import time

import pytest

from pentestdag.core import registry
from pentestdag.core.context import ExecutionContext
from pentestdag.core.dag import ExecutionDAG
from pentestdag.core.engine import Engine
from pentestdag.core.node_base import BaseNode, NodeResult, NodeStatus
from pentestdag.core.playbook import Playbook


class ScriptedNode(BaseNode):
    """Test-only node driven by `spec.params`:

    - `behaviors`: list consumed one per call (the last entry repeats once
      exhausted) — each is "ok", "fail_exception", "fail_result", or "sleep".
    - `sleep_seconds`: duration for the "sleep" behavior.

    The engine constructs one instance per node id and reuses it across that
    node's retry attempts, so `self.calls` correctly tracks attempt number.
    """

    def __init__(self, spec) -> None:
        super().__init__(spec)
        self.calls = 0

    async def run(self, context: ExecutionContext) -> NodeResult:
        self.calls += 1
        behaviors = self.spec.params.get("behaviors", ["ok"])
        behavior = behaviors[min(self.calls, len(behaviors)) - 1]

        if behavior == "sleep":
            await asyncio.sleep(self.spec.params.get("sleep_seconds", 0))
            return NodeResult(status=NodeStatus.COMPLETED, summary="slept")
        if behavior == "fail_exception":
            raise RuntimeError(f"scripted failure on call {self.calls}")
        if behavior == "fail_result":
            return NodeResult(status=NodeStatus.FAILED, error="scripted FAILED result")
        return NodeResult(status=NodeStatus.COMPLETED, summary=f"ok on call {self.calls}")


@pytest.fixture(autouse=True)
def _scripted_registered():
    registry._reset_for_tests()
    registry.register_node("scripted")(ScriptedNode)
    yield
    registry._reset_for_tests()


def _node(node_id: str, **overrides) -> dict:
    base = {"id": node_id, "type": "scripted", "active": False, "timeout_seconds": 5}
    base.update(overrides)
    return base


def _engine(nodes: list[dict]) -> Engine:
    playbook = Playbook.model_validate({"name": "test", "nodes": nodes})
    dag = ExecutionDAG(playbook, inject_gate=False)
    return Engine(dag, ExecutionContext())


@pytest.mark.asyncio
async def test_single_node_completes() -> None:
    engine = _engine([_node("a")])
    result = await engine.run()
    assert result.statuses["a"] == NodeStatus.COMPLETED
    assert result.node_results["a"].status == NodeStatus.COMPLETED
    assert not result.halted


@pytest.mark.asyncio
async def test_independent_nodes_run_concurrently() -> None:
    nodes = [
        _node("a", params={"behaviors": ["sleep"], "sleep_seconds": 0.2}),
        _node("b", params={"behaviors": ["sleep"], "sleep_seconds": 0.2}),
    ]
    engine = _engine(nodes)
    start = time.monotonic()
    result = await engine.run()
    elapsed = time.monotonic() - start

    assert result.statuses["a"] == NodeStatus.COMPLETED
    assert result.statuses["b"] == NodeStatus.COMPLETED
    # Sequential would take >= 0.4s; concurrent should be close to 0.2s.
    assert elapsed < 0.35


@pytest.mark.asyncio
async def test_retry_then_succeed() -> None:
    nodes = [_node("a", retry=1, params={"behaviors": ["fail_exception", "ok"]})]
    engine = _engine(nodes)
    result = await engine.run()

    assert result.statuses["a"] == NodeStatus.COMPLETED
    assert len(engine.context.failure_summaries["a"]) == 1
    assert "raised RuntimeError" in engine.context.failure_summaries["a"][0]


@pytest.mark.asyncio
async def test_retry_exhausted_marks_failed() -> None:
    nodes = [_node("a", retry=1, params={"behaviors": ["fail_exception"]})]
    engine = _engine(nodes)
    result = await engine.run()

    assert result.statuses["a"] == NodeStatus.FAILED
    assert len(engine.context.failure_summaries["a"]) == 2  # both attempts failed
    assert result.node_results["a"].error is not None


@pytest.mark.asyncio
async def test_node_returning_failed_result_is_treated_as_failure() -> None:
    nodes = [_node("a", params={"behaviors": ["fail_result"]})]
    engine = _engine(nodes)
    result = await engine.run()
    assert result.statuses["a"] == NodeStatus.FAILED


@pytest.mark.asyncio
async def test_timeout_counts_as_failure() -> None:
    nodes = [
        _node(
            "a",
            timeout_seconds=1,
            params={"behaviors": ["sleep"], "sleep_seconds": 5},
        )
    ]
    engine = _engine(nodes)
    result = await engine.run()

    assert result.statuses["a"] == NodeStatus.FAILED
    assert "timed out" in engine.context.failure_summaries["a"][0]


@pytest.mark.asyncio
async def test_on_failure_skip_downstream_skips_descendants() -> None:
    nodes = [
        _node("a", on_failure="skip_downstream", params={"behaviors": ["fail_exception"]}),
        _node("b", depends_on=["a"]),
        _node("c", depends_on=["b"]),
        _node("d"),  # independent, unaffected
    ]
    engine = _engine(nodes)
    result = await engine.run()

    assert result.statuses["a"] == NodeStatus.FAILED
    assert result.statuses["b"] == NodeStatus.SKIPPED
    assert result.statuses["c"] == NodeStatus.SKIPPED
    assert result.statuses["d"] == NodeStatus.COMPLETED
    assert not result.halted


@pytest.mark.asyncio
async def test_on_failure_continue_lets_downstream_run() -> None:
    nodes = [
        _node("a", on_failure="continue", params={"behaviors": ["fail_exception"]}),
        _node("b", depends_on=["a"]),
    ]
    engine = _engine(nodes)
    result = await engine.run()

    assert result.statuses["a"] == NodeStatus.FAILED
    assert result.statuses["b"] == NodeStatus.COMPLETED


@pytest.mark.asyncio
async def test_on_failure_halt_stops_the_run() -> None:
    nodes = [
        _node("a", on_failure="halt", params={"behaviors": ["fail_exception"]}),
        _node("b", depends_on=["a"]),
        _node("c", depends_on=["b"]),
        _node("d"),  # same generation as a: already running, completes normally
    ]
    engine = _engine(nodes)
    result = await engine.run()

    assert result.halted
    assert result.halted_at == "a"
    assert result.statuses["a"] == NodeStatus.FAILED
    assert result.statuses["d"] == NodeStatus.COMPLETED
    assert result.statuses["b"] == NodeStatus.SKIPPED
    assert result.statuses["c"] == NodeStatus.SKIPPED


@pytest.mark.asyncio
async def test_run_result_reports_every_node() -> None:
    nodes = [_node("a"), _node("b", depends_on=["a"])]
    engine = _engine(nodes)
    result = await engine.run()
    assert set(result.statuses.keys()) == {"a", "b"}
    assert set(result.node_results.keys()) == {"a", "b"}


class FakeRunManager:
    """Records log_event/write_context_snapshot calls instead of touching
    the filesystem — RunManager's own I/O is tested in test_run_manager.py;
    these tests only need to confirm the engine calls it correctly."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []
        self.snapshot_calls = 0

    def log_event(self, event: str, **fields) -> None:
        self.events.append((event, fields))

    def write_context_snapshot(self, context) -> None:
        self.snapshot_calls += 1


@pytest.mark.asyncio
async def test_run_manager_receives_lifecycle_events() -> None:
    playbook = Playbook.model_validate({"name": "test", "nodes": [_node("a")]})
    dag = ExecutionDAG(playbook, inject_gate=False)
    run_manager = FakeRunManager()
    engine = Engine(dag, ExecutionContext(run_manager=run_manager))

    await engine.run()

    event_names = [name for name, _ in run_manager.events]
    assert event_names == ["run_started", "node_started", "node_completed", "run_finished"]
    assert run_manager.snapshot_calls == 1


@pytest.mark.asyncio
async def test_run_manager_receives_skip_events() -> None:
    nodes = [
        _node("a", on_failure="skip_downstream", params={"behaviors": ["fail_exception"]}),
        _node("b", depends_on=["a"]),
    ]
    playbook = Playbook.model_validate({"name": "test", "nodes": nodes})
    dag = ExecutionDAG(playbook, inject_gate=False)
    run_manager = FakeRunManager()
    engine = Engine(dag, ExecutionContext(run_manager=run_manager))

    await engine.run()

    event_names = [name for name, _ in run_manager.events]
    assert "node_skipped" in event_names
    skip_event = next(fields for name, fields in run_manager.events if name == "node_skipped")
    assert skip_event["node_id"] == "b"


@pytest.mark.asyncio
async def test_no_run_manager_is_a_silent_noop() -> None:
    # Every other test in this file already exercises this path (no
    # run_manager passed); this just asserts it explicitly.
    engine = _engine([_node("a")])
    assert engine.context.run_manager is None
    result = await engine.run()
    assert result.statuses["a"] == NodeStatus.COMPLETED
