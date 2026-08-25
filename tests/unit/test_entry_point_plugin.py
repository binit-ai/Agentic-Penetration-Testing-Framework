"""Verifies the out-of-tree plugin in examples/custom_playbook_example/ is
discoverable for real via entry_points — not mocked. Requires that example
package to be `pip install -e`'d in this environment; see its README. If
it isn't installed, this is a real gap this test is meant to catch, not
something to skip around.
"""

from pentestdag.core import registry


def test_out_of_tree_plugin_is_discoverable_via_entry_points() -> None:
    registry._reset_for_tests()  # also clears the "entry points already loaded" cache
    try:
        node_cls = registry.get_node_class("findings_summary_node")
        assert node_cls.__name__ == "FindingsSummaryNode"
        assert node_cls.__module__ == "custom_pentestdag_plugin.nodes"
    finally:
        registry._reset_for_tests()
