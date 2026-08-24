from pathlib import Path

import pytest

from pentestdag.core.context import ExecutionContext
from pentestdag.core.dag import ExecutionDAG
from pentestdag.core.node_base import NodeResult, NodeStatus
from pentestdag.core.playbook import Playbook
from pentestdag.core.registry import _reset_for_tests, register_node
from pentestdag.core.scope import AuthorizationScope
from pentestdag.nodes.report import ReportNode
from tests.unit.test_node_base import FakeNode


def _good_finding(**overrides) -> dict:
    base = dict(
        title="Reflected XSS",
        severity="high",
        affected_endpoint="https://example.com/search?q=",
        description="desc",
        evidence="evidence",
        remediation="sanitize input",
        validated=True,
        validation_evidence="replayed the request, payload fired",
    )
    base.update(overrides)
    return base


def _dag_with_report(upstream_active: bool = False) -> ExecutionDAG:
    _reset_for_tests()
    register_node("fake")(FakeNode)
    register_node("report_node")(ReportNode)
    pb = Playbook.model_validate(
        {
            "name": "t",
            "nodes": [
                {"id": "triage", "type": "fake", "active": upstream_active},
                {"id": "report", "type": "report_node", "depends_on": ["triage"], "active": False},
            ],
        }
    )
    return ExecutionDAG(pb, inject_gate=False)


@pytest.mark.asyncio
async def test_renders_findings_and_report_without_run_dir() -> None:
    dag = _dag_with_report()
    context = ExecutionContext(dag=dag)
    context.record_result(
        "triage", NodeResult(status=NodeStatus.COMPLETED, findings=[_good_finding()])
    )

    node = ReportNode(dag.spec_for("report"))
    result = await node.run(context)

    assert result.status == NodeStatus.COMPLETED
    doc = result.artifacts["findings_document"]
    assert len(doc["findings"]) == 1
    assert doc["findings"][0]["source_node"] == "triage"
    assert doc["findings"][0]["id"]  # auto-assigned
    assert "Reflected XSS" in result.artifacts["report_markdown"]
    assert "## Validated Findings" in result.artifacts["report_markdown"]


@pytest.mark.asyncio
async def test_writes_files_when_run_dir_set(tmp_path: Path) -> None:
    dag = _dag_with_report()
    context = ExecutionContext(dag=dag, run_dir=tmp_path / "run1")
    context.record_result("triage", NodeResult(status=NodeStatus.COMPLETED, findings=[_good_finding()]))

    node = ReportNode(dag.spec_for("report"))
    await node.run(context)

    findings_path = tmp_path / "run1" / "findings.json"
    report_path = tmp_path / "run1" / "report.md"
    assert findings_path.exists()
    assert report_path.exists()
    assert "Reflected XSS" in report_path.read_text()


@pytest.mark.asyncio
async def test_unconfirmed_finding_in_separate_section() -> None:
    dag = _dag_with_report()
    context = ExecutionContext(dag=dag)
    context.record_result(
        "triage",
        NodeResult(
            status=NodeStatus.COMPLETED,
            findings=[_good_finding(id="v1", validated=True), _good_finding(id="u1", validated=False)],
        ),
    )

    node = ReportNode(dag.spec_for("report"))
    result = await node.run(context)

    doc = result.artifacts["findings_document"]
    validated_ids = {f["id"] for f in doc["findings"] if f["validated"]}
    unconfirmed_ids = {f["id"] for f in doc["findings"] if not f["validated"]}
    assert len(validated_ids) == 1
    assert len(unconfirmed_ids) == 1
    assert "## Unconfirmed Findings" in result.artifacts["report_markdown"]


@pytest.mark.asyncio
async def test_invalid_finding_data_fails_cleanly() -> None:
    dag = _dag_with_report()
    context = ExecutionContext(dag=dag)
    context.record_result(
        "triage",
        NodeResult(status=NodeStatus.COMPLETED, findings=[{"title": "missing required fields"}]),
    )

    node = ReportNode(dag.spec_for("report"))
    result = await node.run(context)

    assert result.status == NodeStatus.FAILED
    assert "invalid finding data" in result.error


@pytest.mark.asyncio
async def test_no_upstream_results_fails_cleanly() -> None:
    dag = _dag_with_report()
    context = ExecutionContext(dag=dag)  # nothing recorded for "triage"

    node = ReportNode(dag.spec_for("report"))
    result = await node.run(context)

    assert result.status == NodeStatus.FAILED
    assert "no upstream" in result.error


@pytest.mark.asyncio
async def test_target_resolved_from_authorization_scope() -> None:
    dag = _dag_with_report()
    scope = AuthorizationScope.for_single_host("example.com", authorized_by="alice")
    context = ExecutionContext(dag=dag, scope=scope)
    context.record_result("triage", NodeResult(status=NodeStatus.COMPLETED, findings=[_good_finding()]))

    node = ReportNode(dag.spec_for("report"))
    result = await node.run(context)

    assert result.artifacts["findings_document"]["target"] == "example.com"


@pytest.mark.asyncio
async def test_target_falls_back_to_params_without_real_scope() -> None:
    dag = _dag_with_report()
    context = ExecutionContext(dag=dag, scope=None)
    context.record_result("triage", NodeResult(status=NodeStatus.COMPLETED, findings=[_good_finding()]))

    spec = dag.spec_for("report")
    spec.params["target"] = "example.org"
    node = ReportNode(spec)
    result = await node.run(context)

    assert result.artifacts["findings_document"]["target"] == "example.org"
