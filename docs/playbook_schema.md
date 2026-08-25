# Playbook schema

A playbook is a YAML file defining a DAG of nodes. It's parsed and
structurally validated by `pentestdag.core.playbook.Playbook` (pydantic);
node-type resolution and graph acyclicity are checked separately when the
DAG is built (`pentestdag.core.dag.ExecutionDAG`), since those need the node
registry and `networkx`.

## Top level

```yaml
name: my_playbook          # required, non-empty
nodes:                     # required, at least one node
  - id: ...
    type: ...
    ...
```

## Node fields

| Field | Type | Default | Meaning |
|---|---|---|---|
| `id` | string | — (required) | Unique within the playbook. `authorization_gate` is reserved — it's the engine-injected node, not something you declare. |
| `type` | string | — (required) | A registered node type (`pentestdag list-nodes`). Checked when the DAG is built, not when the playbook is parsed. |
| `depends_on` | list[string] | `[]` | Other node ids in this playbook. Must reference declared ids; a node can't depend on itself; the graph (once built) must be acyclic. |
| `timeout_seconds` | int | `300` | Per-attempt wall-clock limit, enforced by the engine (`asyncio.wait_for`) — not something a node implementation manages itself. |
| `max_iterations` | int | `15` | For `AgentNode`-based types: the tool-use loop's hard cap on model turns before the node fails. Ignored by deterministic node types. |
| `retry` | int | `0` | Additional attempts after the first on failure. Total attempts = `retry + 1`. |
| `on_failure` | `skip_downstream` \| `halt` \| `continue` | `skip_downstream` | What happens once retries are exhausted. `skip_downstream` marks every transitive dependent `SKIPPED`; `halt` stops the whole run; `continue` just moves on, leaving dependents free to run (and potentially fail on their own for unrelated reasons). |
| `tools` | list[string] | `[]` | Tool names (`pentestdag list-tools`) this node's `AgentNode` loop may call. Ignored by non-agent node types. |
| `params` | dict | `{}` | Free-form. `params.model` overrides the run's default model for this node. Overridable per-run via `--set NODE_ID.PARAM=VALUE`. |
| `prompt_overrides` | dict[str, str] | `{}` | For `AgentNode`-based types: `prompt_overrides.phase_instructions` is the playbook-authored instructions folded into the node's system prompt (see `agents/prompts.py`). This is the main thing a playbook author writes — everything else in the prompt is constant across node types. |
| `active` | bool | `true` | Whether this node performs active scanning/exploitation against the target. Every `active: true` node gets a structurally-injected dependency on the built-in `authorization_gate` node when the DAG is built — see `docs/safety.md`. Purely passive nodes (deterministic rendering, read-only reasoning over already-fetched data) should set this `false`. |

## Concurrency

Nodes with no dependency relationship to each other run concurrently, one
`asyncio.TaskGroup` per topological generation
(`ExecutionDAG.generations()`). A generation only starts once every node in
every prior generation has finished (succeeded, failed, or been skipped) —
see `core/engine.py`'s module docstring for why that's an acceptable
simplification here.

## Minimal example

```yaml
name: quick_headers_and_tls_check
nodes:
  - id: header_tls_check
    type: header_tls_agent
    active: true
    tools: [http_request]
    prompt_overrides:
      phase_instructions: |
        Fetch the target URL provided for this run and check for missing
        security headers.

  - id: report
    type: report_node
    active: false
    depends_on: [header_tls_check]
```

See `pentestdag/playbooks/*.yaml` for the shipped examples, including
branching (`auth_bypass_focused.yaml`) and the full
validate/triage/report chain (`web_recon_and_vuln_scan.yaml`).
