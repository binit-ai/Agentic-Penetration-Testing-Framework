# Custom playbook example: an out-of-tree node plugin

This is a complete, separately-installable package proving PLAN.md's
pluggability story: a new node type doesn't require forking or vendoring
`pentestdag` — it's a normal Python package that declares a
`pentestdag.nodes` entry point.

## What's here

- `custom_pentestdag_plugin/nodes.py` — `FindingsSummaryNode`, registered
  under the type name `findings_summary_node`. Deterministic (no LLM
  call): it counts findings across its upstream nodes and emits a summary.
- `pyproject.toml` — the entry point declaration that makes it discoverable:
  ```toml
  [project.entry-points."pentestdag.nodes"]
  findings_summary_node = "custom_pentestdag_plugin.nodes:FindingsSummaryNode"
  ```
- `playbook.yaml` — a 2-node playbook using this new type alongside the
  built-in `header_tls_agent`.

## Try it

From the `pentestdag` repo root, with its virtualenv active:

```bash
pip install -e examples/custom_playbook_example/
pentestdag list-nodes            # findings_summary_node now appears
pentestdag validate-playbook examples/custom_playbook_example/playbook.yaml
pentestdag run https://example.com \
  --playbook examples/custom_playbook_example/playbook.yaml \
  --dry-run
```

No changes to `pentestdag`'s own source were needed for any of this —
`core.registry.get_node_class` discovers `findings_summary_node` at
lookup time via `importlib.metadata.entry_points`.

See `docs/writing_a_node.md` for the general contract this node type
follows.
