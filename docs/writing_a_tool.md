# Writing a tool

A tool is an async function an `AgentNode` can call. Every tool is
validated (pydantic) and scope-checked (`tools/base.py`'s `call_tool`)
before it ever runs — a node type never calls a tool function directly.

## The contract

```python
class MyToolParams(ToolParams):
    url: str
    timeout_seconds: float = 10.0

    def target_host(self) -> str | None:
        """Required for any tool that touches the network — this is what
        gets scope-checked. Omit the override only if `touches_network=False`."""
        return urlparse(self.url).hostname


@register_tool(
    "my_tool",
    description="One sentence the model sees as this tool's description.",
    params_model=MyToolParams,
)
async def my_tool(context: ExecutionContext, params: MyToolParams) -> ToolResult:
    ...
    return ToolResult(ok=True, output={...})
```

- **`target_host()` is not optional for a network tool.** `call_tool` fails
  CLOSED: if `touches_network=True` (the default) and `target_host()`
  returns falsy, or `context.scope` isn't set, or the host isn't in scope,
  the call is refused with `error_category=OUT_OF_SCOPE` — the tool
  function itself never runs. See `docs/safety.md`. Only pass
  `touches_network=False` for a tool that genuinely never leaves the
  container/process (a pure computation, a local file check).
- **Return `ToolResult(ok=False, error=..., error_category=...)` for a
  failure, don't raise** — `AgentNode`'s self-correction logic reads
  `error_category` (`TIMEOUT`, `CONNECTION_ERROR`, `TARGET_ERROR`,
  `VALIDATION_ERROR`, `PARSE_ERROR`, `OUT_OF_SCOPE`) to help the model
  diagnose *why* a call failed rather than blindly repeating it. An
  uncaught exception here isn't scope-checked-refused, it's a bug.
- **Validate real constraints in the params model**, not just types.
  `port_scan_tool.PortScanParams` caps the total port count; the built-in
  tools that fan out to enum choices (`content_discovery_tool`'s
  `Wordlist`, `nuclei_tool`'s `NucleiTag`) do it via a fixed `enum`, not a
  free-text field the model could put anything into — that's deliberate:
  the LLM's JSON input should never reach a shell/subprocess/template as
  an unconstrained string.

## Shelling out safely

If your tool needs to run an external binary, use
`tools/sandbox.py`'s `run_subprocess`/`run_in_docker` — **never**
`subprocess` with `shell=True` and never build a command by string
concatenation. Both take `argv: list[str]`; each element is one literal
argument to `execve`, so there's no shell to inject into even with
attacker-controlled input (see
`tests/unit/test_sandbox.py::test_argv_list_prevents_shell_injection` for
a real, unmocked proof of this). `run_in_docker` wraps the same primitive
with `docker run --rm`; see `port_scan_tool.py`/`nuclei_tool.py` for real
examples, including resource-hardening flags
(`python_sandbox_tool.py`'s `--read-only`/`--cap-drop=ALL`/memory-and-CPU
caps) for a tool running less-trusted content.

## Registering it

Same mechanism as node types (`docs/writing_a_node.md`): add the
`@register_tool(...)` call to a module, then make sure that module
actually gets imported — either by `pentestdag/tools/__init__.py` (in-tree)
or by importing it from your own plugin package's `__init__.py`
(out-of-tree; there's no `pentestdag.tools` entry-points group today, only
`pentestdag.nodes` — an out-of-tree tool needs to ship inside a node
module that imports it, or you register it directly from your plugin's own
`register_node`-carrying module before defining the node that uses it).

## Testing a tool

Mock at the boundary the real world enters at, not deeper. For an
in-process tool (`http_tool.py`), that's `httpx.MockTransport` — see
`tests/unit/test_http_tool.py`. For a Docker-backed tool, that's
`run_in_docker` itself — see `tests/unit/test_port_scan_tool.py` for the
pattern (monkeypatch the module's `run_in_docker` name, assert on the
`argv` it was called with). Where you actually have Docker available,
also spot-check the real command syntax once by hand against a
you-are-explicitly-authorized-to-scan target (this project used
`scanme.nmap.org` for `nmap`/`nuclei` during development) — a mocked test
proves your *wiring*, not that the flags you chose are valid.
