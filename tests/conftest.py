"""Shared test fixtures.

Ensures every test starts with the full set of built-in node types and
tools registered — matching what a real `pentestdag` process looks like
after `import pentestdag.nodes` / `import pentestdag.tools` — rather than
depending on which other test file happened to run first and populate (or
wipe, via `_reset_for_tests()`) the global module-level registries. Tests
that want an isolated/empty registry (e.g. test_registry.py, test_dag.py)
already call `_reset_for_tests()` themselves as their own setup, which
still works fine on top of this: whichever reset happens last wins by the
time the test body runs.
"""

from __future__ import annotations

import importlib
import sys

import pytest

from pentestdag.core import registry
from pentestdag.tools import base as tools_base

_NODE_MODULES = [
    "authorization_gate",
    "content_discovery",
    "header_tls_check",
    "recon",
    "report",
    "triage",
    "validate",
    "vuln_scan",
]
_TOOL_MODULES = [
    "content_discovery_tool",
    "http_tool",
    "nuclei_tool",
    "port_scan_tool",
    "python_sandbox_tool",
]


def _import_or_reload(module_name: str) -> None:
    """Exactly one execution of `module_name`'s top-level code, whether or
    not it's already been imported.

    `importlib.reload(importlib.import_module(name))` looks equivalent but
    isn't: if `name` isn't in `sys.modules` yet, `import_module` itself
    runs the module body once (registering its node/tool type), and the
    immediately-following `reload` runs it *again* — two distinct class
    objects registered under the same name, one reset ago, which
    `register_node`'s collision guard correctly rejects. This only ever
    surfaced when a module hadn't been imported by anything else yet
    (e.g. running a single test file in isolation), which is exactly the
    case this fixture needs to be correct for.
    """
    if module_name in sys.modules:
        importlib.reload(sys.modules[module_name])
    else:
        importlib.import_module(module_name)


def _reload_builtins() -> None:
    # Reset immediately before repopulating (not just once by the fixture
    # below) so this is safe to call more than once in a row with no
    # teardown in between.
    registry._reset_for_tests()
    tools_base._reset_for_tests()
    for name in _NODE_MODULES:
        _import_or_reload(f"pentestdag.nodes.{name}")
    for name in _TOOL_MODULES:
        _import_or_reload(f"pentestdag.tools.{name}")


@pytest.fixture(autouse=True)
def _builtin_registrations():
    _reload_builtins()
    yield
