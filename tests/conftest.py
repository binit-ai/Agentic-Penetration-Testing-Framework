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


def _reload_builtins() -> None:
    for name in _NODE_MODULES:
        importlib.reload(importlib.import_module(f"pentestdag.nodes.{name}"))
    for name in _TOOL_MODULES:
        importlib.reload(importlib.import_module(f"pentestdag.tools.{name}"))


@pytest.fixture(autouse=True)
def _builtin_registrations():
    registry._reset_for_tests()
    tools_base._reset_for_tests()
    _reload_builtins()
    yield
