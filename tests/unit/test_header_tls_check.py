import importlib

from pentestdag.agents.agent_node import AgentNode
from pentestdag.core import registry


def test_header_tls_agent_registers_as_agent_node() -> None:
    registry._reset_for_tests()
    try:
        # Reload the submodule directly, not just the pentestdag.nodes
        # package: `from pentestdag.nodes import header_tls_check` in
        # __init__.py is a no-op once the submodule is already cached in
        # sys.modules (e.g. via an earlier `import pentestdag.cli` in this
        # test session), so reloading the package alone wouldn't re-run
        # header_tls_check's register_node call.
        import pentestdag.nodes.header_tls_check as header_tls_check

        importlib.reload(header_tls_check)
        assert registry.get_node_class("header_tls_agent") is AgentNode
    finally:
        registry._reset_for_tests()
