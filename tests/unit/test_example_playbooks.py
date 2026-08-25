from pathlib import Path

import pentestdag.nodes  # noqa: F401 - registers every built-in node type
from pentestdag.core.dag import ExecutionDAG
from pentestdag.core.playbook import Playbook

_PLAYBOOKS_DIR = Path(__file__).resolve().parent.parent.parent / "pentestdag" / "playbooks"


def test_web_recon_and_vuln_scan_loads_and_builds() -> None:
    path = _PLAYBOOKS_DIR / "web_recon_and_vuln_scan.yaml"
    playbook = Playbook.from_yaml(path)
    dag = ExecutionDAG(playbook)  # gate injection on, matching a real run

    generations = dag.generations()
    # authorization_gate first, then recon, then the concurrent branch, ...
    assert generations[0] == ["authorization_gate"]
    assert generations[1] == ["recon"]
    assert set(generations[2]) == {"content_discovery", "tech_fingerprint"}
    assert generations[3] == ["vuln_scan"]
    assert generations[4] == ["validate"]
    assert generations[5] == ["triage"]
    assert generations[6] == ["report"]


def test_web_recon_and_vuln_scan_gates_every_active_node() -> None:
    path = _PLAYBOOKS_DIR / "web_recon_and_vuln_scan.yaml"
    dag = ExecutionDAG(Playbook.from_yaml(path))

    for node in dag.playbook.nodes:
        if node.active:
            assert "authorization_gate" in dag.predecessors(node.id), f"{node.id} is active but not gated"

    # triage/report are pure reasoning/rendering — no network tools, not gated
    assert dag.predecessors("triage") == ["validate"]
    assert dag.predecessors("report") == ["triage"]


def test_quick_headers_and_tls_check_is_two_nodes_plus_the_gate() -> None:
    path = _PLAYBOOKS_DIR / "quick_headers_and_tls_check.yaml"
    playbook = Playbook.from_yaml(path)
    assert len(playbook.nodes) == 2  # "2-node" per PLAN.md — the gate isn't authored

    dag = ExecutionDAG(playbook)
    assert dag.generations() == [
        ["authorization_gate"],
        ["header_tls_check"],
        ["report"],
    ]
    assert dag.predecessors("header_tls_check") == ["authorization_gate"]
    assert dag.predecessors("report") == ["header_tls_check"]


def test_quick_headers_and_tls_check_uses_only_existing_node_types() -> None:
    path = _PLAYBOOKS_DIR / "quick_headers_and_tls_check.yaml"
    playbook = Playbook.from_yaml(path)
    assert {n.type for n in playbook.nodes} == {"header_tls_agent", "report_node"}


def test_auth_bypass_focused_loads_and_branches_concurrently() -> None:
    path = _PLAYBOOKS_DIR / "auth_bypass_focused.yaml"
    dag = ExecutionDAG(Playbook.from_yaml(path))

    generations = dag.generations()
    assert generations[0] == ["authorization_gate"]
    assert generations[1] == ["recon"]
    assert set(generations[2]) == {"session_analysis", "idor_probe"}
    assert generations[3] == ["triage"]
    assert generations[4] == ["report"]


def test_auth_bypass_focused_branches_share_a_node_type() -> None:
    path = _PLAYBOOKS_DIR / "auth_bypass_focused.yaml"
    playbook = Playbook.from_yaml(path)
    by_id = {n.id: n for n in playbook.nodes}

    # Same node type, differentiated purely by YAML — no new Python needed.
    assert by_id["session_analysis"].type == by_id["idor_probe"].type == "vuln_scan_agent"
    assert (
        by_id["session_analysis"].prompt_overrides["phase_instructions"]
        != by_id["idor_probe"].prompt_overrides["phase_instructions"]
    )


def test_auth_bypass_focused_gates_every_active_node() -> None:
    path = _PLAYBOOKS_DIR / "auth_bypass_focused.yaml"
    dag = ExecutionDAG(Playbook.from_yaml(path))

    for node in dag.playbook.nodes:
        if node.active:
            assert "authorization_gate" in dag.predecessors(node.id), f"{node.id} is active but not gated"
