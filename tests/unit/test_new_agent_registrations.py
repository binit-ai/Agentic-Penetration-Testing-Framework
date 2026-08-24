import importlib

import pytest

from pentestdag.agents.agent_node import AgentNode
from pentestdag.core import registry


@pytest.mark.parametrize(
    "module_path, type_name",
    [
        ("pentestdag.nodes.recon", "recon_agent"),
        ("pentestdag.nodes.content_discovery", "content_discovery_agent"),
        ("pentestdag.nodes.vuln_scan", "vuln_scan_agent"),
        ("pentestdag.nodes.validate", "validate_agent"),
        ("pentestdag.nodes.triage", "triage_agent"),
    ],
)
def test_registers_as_agent_node(module_path: str, type_name: str) -> None:
    registry._reset_for_tests()
    try:
        module = importlib.import_module(module_path)
        importlib.reload(module)
        assert registry.get_node_class(type_name) is AgentNode
    finally:
        registry._reset_for_tests()
