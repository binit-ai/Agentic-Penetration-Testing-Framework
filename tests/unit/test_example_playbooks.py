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
