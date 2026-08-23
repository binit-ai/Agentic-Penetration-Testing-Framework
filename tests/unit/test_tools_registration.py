import pentestdag.tools as tools_pkg


def test_tools_package_imports_all_builtin_tool_modules() -> None:
    # Regression test: tools/__init__.py previously had no imports at all,
    # so `import pentestdag.tools` never registered anything on its own —
    # get_tool("http_request") would raise at run time even in a real CLI
    # run, despite the module existing and its tests passing (they import
    # the submodule directly). Checking these attributes confirms
    # __init__.py actually imports each submodule, which is what runs its
    # @register_tool call.
    for name in ("http_tool", "port_scan_tool", "content_discovery_tool", "nuclei_tool"):
        assert hasattr(tools_pkg, name), f"pentestdag.tools does not import {name}"
