# Writing a node type

Most new pentesting methodology needs **zero new Python**. Every built-in
agentic node type (`recon_agent`, `content_discovery_agent`,
`vuln_scan_agent`, `validate_agent`, `triage_agent`, `header_tls_agent`) is
just `AgentNode` registered under a friendly name:

```python
# pentestdag/nodes/recon.py
from pentestdag.agents.agent_node import AgentNode
from pentestdag.core.registry import register_node

register_node("recon_agent")(AgentNode)
```

A playbook author differentiates behavior entirely through YAML —
`phase_instructions`, `tools`, `params` (see `docs/playbook_schema.md`).
**Reach for a new node type only when you need genuinely new *code*
behavior** the generic tool-use loop can't express: a deterministic
transformation with no LLM call (`report_node`), or a node that manages
its own stateful protocol beyond "call tools, then call finish".

## The `BaseNode` contract

```python
class BaseNode(ABC):
    def __init__(self, spec: NodeSpec) -> None:
        self.spec = spec

    @abstractmethod
    async def run(self, context: ExecutionContext) -> NodeResult:
        ...
```

- Constructed as `NodeClass(spec)` — exactly one positional arg — by both
  the registry-driven engine and by tests. Don't add required constructor
  parameters; if a node needs a shared dependency (an LLM client, the DAG,
  a run manager), read it off `context` at run time instead — see how
  `AgentNode` does this (`context.llm_client`, `context.dag`,
  `context.run_manager`). This keeps every node type constructible the
  same way.
- **Timeouts and retries are the engine's job, not yours.** `run()` should
  just do the work; `core/engine.py` wraps every attempt in
  `asyncio.wait_for(..., timeout=spec.timeout_seconds)` and handles
  `spec.retry` and `spec.on_failure`. Don't implement your own timeout or
  retry loop inside `run()`.
- Return a `NodeResult`:

  ```python
  @dataclass
  class NodeResult:
      status: NodeStatus            # COMPLETED or FAILED (engine sets RUNNING/SKIPPED itself)
      summary: str = ""
      findings: list[dict[str, Any]] = field(default_factory=list)
      artifacts: dict[str, Any] = field(default_factory=dict)
      error: str | None = None      # set only when status is FAILED
  ```

  `findings` and `artifacts` are what downstream nodes see via
  `context.upstream_results(node_id)` — `artifacts` for structured data
  (`{"discovered_paths": [...]}`), `findings` for candidate/final findings
  (shape varies by phase; `report_node` is what finally validates against
  `report/schema.py`'s `Finding`).
- Raising an exception from `run()` is fine — the engine catches it and
  treats it as a failed attempt, same as returning `NodeResult(status=FAILED)`.
  Don't swallow errors just to avoid this; a caught-and-reported exception
  gives the engine's self-correction logic (a failure summary the next
  retry attempt sees) something real to work with.

## A minimal deterministic example

```python
# my_plugin/nodes.py
from pentestdag.core.node_base import BaseNode, NodeResult, NodeStatus
from pentestdag.core.registry import register_node


@register_node("findings_summary_node")
class FindingsSummaryNode(BaseNode):
    """No LLM call: counts findings across upstream nodes."""

    async def run(self, context) -> NodeResult:
        upstream = context.upstream_results(self.spec.id)
        total = sum(len(r.findings) for r in upstream.values())
        return NodeResult(
            status=NodeStatus.COMPLETED,
            summary=f"{total} finding(s) across {len(upstream)} node(s)",
            artifacts={"total_findings": total},
        )
```

## Registering it

**In-tree** (built into `pentestdag`): add the `@register_node(...)` call
to a module under `pentestdag/nodes/`, and import that module from
`pentestdag/nodes/__init__.py` — importing the package is what runs every
built-in registration.

**Out-of-tree** (a separate installable package, no fork needed): declare
an entry point in the plugin's `pyproject.toml`:

```toml
[project.entry-points."pentestdag.nodes"]
findings_summary_node = "my_plugin.nodes:FindingsSummaryNode"
```

`core.registry.get_node_class` discovers these lazily via
`importlib.metadata.entry_points(group="pentestdag.nodes")` the first time
any node type is looked up — importing the target module is what runs its
`@register_node` call, same mechanism as the in-tree case. See
`examples/custom_playbook_example/` for a complete, working plugin.

## Testing a node type

Don't require Docker or a real API key to unit-test a node's *behavior*.
`AgentNode`'s own tests (`tests/unit/test_agent_node.py`) use a scripted
fake `LLMClient` for exactly this reason. For a deterministic node type,
just construct it with a hand-built `NodeSpec` and `ExecutionContext` and
call `run()` directly — see `tests/unit/test_report_node.py`.
