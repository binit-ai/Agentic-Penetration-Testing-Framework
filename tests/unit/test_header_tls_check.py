from pentestdag.agents.agent_node import AgentNode
from pentestdag.core import registry


def test_header_tls_agent_registers_as_agent_node() -> None:
    registry._reset_for_tests()
    try:
        import importlib

        import pentestdag.nodes as nodes_pkg

        importlib.reload(nodes_pkg)
        assert registry.get_node_class("header_tls_agent") is AgentNode
    finally:
        registry._reset_for_tests()
