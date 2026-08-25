import json
from pathlib import Path

from pentestdag.core.context import ExecutionContext
from pentestdag.core.node_base import NodeResult, NodeStatus
from pentestdag.core.run_manager import RunManager, make_run_dir


def test_make_run_dir_slugifies_and_creates_transcripts_subdir(tmp_path: Path) -> None:
    run_dir = make_run_dir("https://example.com/path?x=1", base_dir=tmp_path)
    assert run_dir.exists()
    assert run_dir.parent == tmp_path
    assert run_dir.name.startswith("https-example-com-path-x-1_")
    assert (run_dir / "transcripts").is_dir()


def test_make_run_dir_falls_back_to_run_for_empty_slug(tmp_path: Path) -> None:
    run_dir = make_run_dir("???", base_dir=tmp_path)
    assert run_dir.name.startswith("run_")


def test_write_manifest(tmp_path: Path) -> None:
    rm = RunManager(tmp_path)
    rm.write_manifest(target="example.com", playbook="web_recon_and_vuln_scan", model="claude-x")

    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["target"] == "example.com"
    assert manifest["playbook"] == "web_recon_and_vuln_scan"
    assert "started_at" in manifest


def test_log_event_appends_jsonl_lines(tmp_path: Path) -> None:
    rm = RunManager(tmp_path)
    rm.log_event("node_started", node_id="recon", type="recon_agent")
    rm.log_event("node_completed", node_id="recon", status="completed")

    lines = (tmp_path / "run_log.jsonl").read_text().strip().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["event"] == "node_started"
    assert first["node_id"] == "recon"
    assert "timestamp" in first


def test_write_context_snapshot_reflects_node_results(tmp_path: Path) -> None:
    rm = RunManager(tmp_path)
    context = ExecutionContext()
    context.record_result(
        "recon", NodeResult(status=NodeStatus.COMPLETED, summary="done", findings=[{"title": "x"}])
    )

    rm.write_context_snapshot(context)

    snapshot = json.loads((tmp_path / "context_snapshot.json").read_text())
    assert snapshot["node_results"]["recon"]["status"] == "completed"
    assert snapshot["node_results"]["recon"]["summary"] == "done"
    assert snapshot["findings"] == [{"title": "x"}]


def test_write_context_snapshot_overwrites_not_appends(tmp_path: Path) -> None:
    rm = RunManager(tmp_path)
    context = ExecutionContext()
    context.record_result("a", NodeResult(status=NodeStatus.COMPLETED))
    rm.write_context_snapshot(context)
    context.record_result("b", NodeResult(status=NodeStatus.COMPLETED))
    rm.write_context_snapshot(context)

    snapshot = json.loads((tmp_path / "context_snapshot.json").read_text())
    assert set(snapshot["node_results"]) == {"a", "b"}


def test_append_transcript_turn(tmp_path: Path) -> None:
    rm = RunManager(tmp_path)
    (tmp_path / "transcripts").mkdir()
    rm.append_transcript_turn("recon", {"role": "user", "text": "begin"})
    rm.append_transcript_turn("recon", {"role": "assistant", "text": "ok"})

    lines = rm.transcript_path("recon").read_text().strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["role"] == "user"
    assert json.loads(lines[1])["role"] == "assistant"


def test_transcripts_are_per_node(tmp_path: Path) -> None:
    rm = RunManager(tmp_path)
    (tmp_path / "transcripts").mkdir()
    rm.append_transcript_turn("recon", {"role": "user"})
    rm.append_transcript_turn("triage", {"role": "user"})

    assert rm.transcript_path("recon") != rm.transcript_path("triage")
    assert rm.transcript_path("recon").exists()
    assert rm.transcript_path("triage").exists()
