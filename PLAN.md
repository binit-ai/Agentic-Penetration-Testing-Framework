# DAG-Based AI Pentesting Tool

## Context

The user wants a pentesting tool that takes a **URL as input** and produces a **vulnerability report**, built around a **DAG** so that other users can adapt it to a different pentesting *methodology* just by swapping configuration — not by editing the core engine. `usestrix/strix` was reviewed as reference: it's an autonomous AI pentesting platform using a "Graph of Agents" (LLM agents for recon/exploitation/post-exploitation), Docker-sandboxed tools (Caido, Playwright, nuclei), and "skills" as its pluggability mechanism for different methodologies.

Working directory `/home/sovit/DAG` is currently empty — this is a greenfield project. Environment check: `python3.11` is available (system default `python3` is EOL 3.8.10), Docker 27.2.0 is present, `networkx`/`PyYAML`/`Jinja2`/`rich` are already installed; `anthropic` and the external scanners (`nmap`, `ffuf`, `nuclei`) are not yet installed.

Decisions confirmed with the user:
- **Node logic is fully LLM-agentic**: each DAG node is a Claude tool-use agent that reasons dynamically within its phase, not a dumb tool wrapper.
- **Reusability = YAML playbook + Python node plugins**: a new pentesting method is a new YAML file (+ occasionally one new node class), with zero edits to the core engine.
- **DAG engine is custom and lightweight** (networkx for graph structure, `asyncio.TaskGroup` for concurrent execution) — no Prefect/Airflow.
- **Scanner tools (nmap/ffuf/nuclei) run inside Docker per tool-call** for isolation and to avoid host-install requirements.
- **Per-node LLM model override** is supported in the playbook schema (falls back to a global default).
- **Python 3.11+** is the target (own virtualenv), for `asyncio.TaskGroup` and modern typing.
- **Python 3.11+**, package name `pentestdag` (working name, easily renamed later).
- **In-run self-correction**: when an agent node hits an error (a failing tool call, an invalid structured output, a crashed/timed-out node attempt), it diagnoses the error and adjusts rather than blindly repeating the same failed action or hard-failing — see "Self-Correction (Error Recovery)" section below.
- **PoC validation before reporting**: candidate findings are re-attempted live and flagged validated/unconfirmed before triage, instead of being reported on first suspicion — see "PoC Validation" section below.
- **Live run dashboard**: a local web view tails a run's existing log/transcript files so a scan can be watched as it happens, not just read afterward — see "Live Dashboard" section below.

A **mandatory, non-skippable authorization/scope gate** is baked into the engine itself (not just a playbook convention) since this tool executes active scans/exploitation attempts against real URLs — this is a required safety property, not optional scope.

## Architecture Overview

```
target URL + playbook YAML
        │
        ▼
 authorization_gate (built-in, engine-injected ahead of every "active" node)
        │
        ▼
 DAG execution (generation-by-generation, independent nodes run concurrently)
   recon_agent ──► content_discovery_agent ──► vuln_scan_agent ──► validate_agent ──► triage_agent ──► report_node
   (each *_agent node = Claude tool-use loop with an allowlisted, sandboxed tool set)
        │                                                                    │
        ▼                                                                    ▼
 findings.json + report.md (+ run_log.jsonl + per-node transcripts) ── tailed live by an optional dashboard
```

Every LLM-agent node shares one loop implementation (`AgentNode`); playbook authors differentiate methodology through YAML (`phase_instructions`, `tools`, `params`, `depends_on`), occasionally adding a new Python node type when genuinely new tool-calling behavior is needed. `validate_agent` is a new stage: it re-attempts each candidate finding for real before triage ever sees it (see "PoC Validation" below).

## Repo Layout

```
DAG/
├── pyproject.toml              # deps, console_script entry point, plugin entry_points group
├── README.md / .env.example / .gitignore / LICENSE
│
├── pentestdag/
│   ├── cli.py                   # Typer app: run / validate-playbook / list-playbooks / list-nodes / list-tools
│   │
│   ├── core/                    # engine internals — no LLM/tool specifics
│   │   ├── playbook.py           # Playbook, NodeSpec pydantic models + YAML loader/validator
│   │   ├── dag.py                 # networkx.DiGraph wrapper, cycle detection, topo generations,
│   │   │                          #   authorization_gate edge injection for `active` nodes
│   │   ├── context.py             # ExecutionContext: shared findings/artifacts store, scope, run dir
│   │   ├── engine.py              # Executor: generation-based async run, retry/timeout, error-cascade policy
│   │   ├── node_base.py           # BaseNode ABC, NodeResult, NodeStatus
│   │   ├── registry.py            # @register_node decorator + entry_points discovery (out-of-tree plugins)
│   │   ├── scope.py               # AuthorizationScope, scope-file schema, is_in_scope()
│   │   ├── run_manager.py         # run dir, run_log.jsonl, manifest.json, transcript persistence
│   │   └── errors.py
│   │
│   ├── llm/
│   │   ├── base.py                # LLMClient ABC — the swap point for future providers
│   │   └── anthropic_client.py    # only module importing the `anthropic` SDK; native tool-use
│   │
│   ├── agents/
│   │   ├── agent_node.py          # AgentNode(BaseNode): the shared Claude tool-use loop
│   │   └── prompts.py             # shared safety/output-contract prompt fragments
│   │
│   ├── nodes/                     # built-in node TYPES (registered plugins)
│   │   ├── authorization_gate.py  # mandatory, deterministic, on_failure=halt
│   │   ├── recon.py               # recon_agent
│   │   ├── content_discovery.py   # content_discovery_agent
│   │   ├── vuln_scan.py           # vuln_scan_agent
│   │   ├── validate.py            # validate_agent (LLM: re-attempts each candidate finding, sets validated/unconfirmed)
│   │   ├── header_tls_check.py    # header_tls_agent (lightweight, no exploitation)
│   │   ├── auth_bypass.py         # auth_bypass_agent
│   │   ├── triage.py              # triage_agent (LLM: dedupe/severity/CVSS/OWASP -> structured findings)
│   │   └── report.py              # report_node (deterministic Jinja2 templater, NOT an LLM node)
│   │
│   ├── tools/                     # allowlisted, typed, sandboxed — callable by agent nodes
│   │   ├── base.py                 # ToolSpec/ToolResult + common scope-check wrapper
│   │   ├── sandbox.py               # run_subprocess()/Docker invocation helpers, argv-list only, no shell=True
│   │   ├── http_tool.py             # httpx-based, in-process, scope-checked
│   │   ├── port_scan_tool.py        # nmap via Docker container
│   │   ├── content_discovery_tool.py# ffuf via Docker container, wordlist selected from a fixed enum
│   │   ├── nuclei_tool.py           # nuclei via Docker container, template-tag allowlist (not free-text -t)
│   │   ├── python_sandbox_tool.py   # restricted PoC script runner, Docker-isolated
│   │   └── dns_whois_tool.py        # passive recon, always allowed (no active gate needed)
│   │
│   ├── report/
│   │   ├── schema.py               # Finding (incl. validated: bool, validation_evidence), FindingsDocument
│   │   └── templates/report.md.j2  # renders validated + unconfirmed findings as distinct sections
│   │
│   ├── dashboard/                  # optional local live-run viewer
│   │   ├── server.py                # FastAPI app: serves the page + an SSE endpoint tailing run_log.jsonl
│   │   └── templates/dashboard.html.j2  # DAG node status + streaming findings, plain JS (no build step)
│   │
│   └── playbooks/                  # shipped example playbooks (YAML)
│       ├── web_recon_and_vuln_scan.yaml
│       ├── quick_headers_and_tls_check.yaml
│       └── auth_bypass_focused.yaml
│
├── tests/
│   ├── unit/        # DAG/playbook parsing, engine w/ FakeNode, scope, agent loop w/ FakeLLMClient, tool arg validation
│   └── integration/  # opt-in, Docker + real API key: OWASP Juice Shop smoke test
│
├── examples/custom_playbook_example/  # proves out-of-tree pluggability (entry_points-based node)
└── docs/  # playbook_schema.md, writing_a_node.md, writing_a_tool.md, safety.md
```

## Core Design Details

**Playbook schema** (`core/playbook.py`): YAML with `name`, `nodes: [{id, type, depends_on, timeout_seconds, max_iterations, retry, on_failure, tools, params (incl. optional `model`), prompt_overrides, active}]`. Validated via pydantic; unknown `type`/`depends_on` fail at load time with a clear error.

**DAG** (`core/dag.py`): `networkx.DiGraph`, `nx.is_directed_acyclic_graph` for cycle detection, `nx.topological_generations()` gives the concurrency grouping — nodes in the same generation run together in one `asyncio.TaskGroup`; a node waits for the full prior generation, which is a deliberate, documented simplification appropriate for phase-based pentesting pipelines.

**ExecutionContext** (`core/context.py`): shared object threaded through the run — `node_results`, flattened `findings`, `artifacts` keyed by node id, `scope`, `run_dir`. Downstream nodes read upstream artifacts via `context.upstream_results(node_id, dag)`; `AgentNode` auto-serializes this into each node's prompt so playbook authors don't write custom glue per node pair.

**Engine** (`core/engine.py`): generation-by-generation execution; per-node `asyncio.wait_for(timeout=...)` + configurable `retry`; three `on_failure` policies — `skip_downstream` (default), `halt`, `continue` — applied uniformly and logged to `run_log.jsonl`.

**AgentNode** (`agents/agent_node.py`): the one tool-use loop shared by every LLM node type. Prompt = safety/output-contract preamble + playbook's `phase_instructions` + allowed-tool descriptions + serialized upstream artifacts + scope reminder. The loop calls the model, executes any requested tools (scope-checked per call), feeds results back, and repeats until the model calls a schema-validated `finish` tool (`summary`, `findings`, `artifacts`) — this is how a `NodeResult` is produced without regex-scraping free text. Hard caps: `max_iterations` (loop) + `timeout_seconds` (engine-enforced wrapper).

**LLM client** (`llm/`): `LLMClient` ABC as the provider swap point; `AnthropicLLMClient` is the only module touching the `anthropic` SDK. Default model configurable via `PENTESTDAG_MODEL`/`--model`; each `NodeSpec.params.model` can override it per node (e.g. a cheaper/faster model for high-volume recon loops, a stronger model for `triage_agent`).

**Tools** (`tools/`): every tool is a `@register_tool` function with a pydantic `Params` model — the LLM's JSON tool-call input is validated before it ever reaches a subprocess/Docker/HTTP call; no tool accepts a raw shell string. `nmap`/`ffuf`/`nuclei` run **inside Docker containers** per invocation (official images), argv built from validated fields only (fixed flag templates, enum-selected wordlists, capped port counts). `python_sandbox` (for PoC verification scripts) is also Docker-isolated. A common wrapper in `tools/base.py` checks `context.scope.is_in_scope(...)` before *every* tool call that touches the network — not just once at the gate — so an agent can't be redirected/pivoted to an out-of-scope host mid-run (open redirect, discovered subdomain, SSRF).

**Mandatory authorization gate** (`core/scope.py`, `nodes/authorization_gate.py`) — enforced at three layers:
1. **CLI**: `run` refuses to start without either `--authorized` (interactive: user must type the target hostname to confirm) or `--scope-file scope.yaml` (headless/CI path, no prompt).
2. **DAG construction**: any `NodeSpec` with `active: true` (default for anything beyond passive DNS/whois) gets a structurally-injected dependency edge from the built-in `authorization_gate` node — a playbook literally cannot construct a graph where an active node runs unguarded, this isn't just convention.
3. **Tool call time**: every scope-relevant tool call re-checks the target against `AuthorizationScope` before executing.

Scope file: `authorized_by`, `authorized_at`, `targets: [{host, include_subdomains}]`, freeform `notes`.

**Report generation**: split by responsibility. `vuln_scan_agent` (and siblings like `auth_bypass_agent`) emit *candidate* findings; `validate_agent` (LLM, see "PoC Validation" below) re-attempts each one and sets `validated`/`validation_evidence`; `triage_agent` (LLM) then dedupes across nodes, assigns severity/CVSS/OWASP category, writes description/remediation, and emits the final structured `findings` list via its `finish` tool — validated findings and clearly-labeled unconfirmed ones both survive triage, they're just never presented as equivalent. `report_node` (deterministic, no LLM call) renders `findings.json` (a `FindingsDocument` of `Finding` objects: id, title, severity, cvss_score, owasp_category, affected_endpoint, description, evidence, remediation, source_node, validated, validation_evidence) and `report.md` via Jinja2, with validated findings and unconfirmed ones in visibly separate sections. This keeps report *rendering* fast/deterministic/testable while keeping the *judgment* where an LLM adds value.

**CLI** (Typer): `pentestdag run <url> --playbook <file> [--authorized|--scope-file ...] [--model ...] [--set k=v] [--dry-run] [--dashboard]`, plus `validate-playbook`, `list-playbooks`, `list-nodes`, `list-tools`, and `view <run_dir>` (serves the same dashboard read-only against a past or still-running run's files). Each run writes to `runs/<target-slug>_<timestamp>/`: `manifest.json`, `run_log.jsonl`, `findings.json`, `report.md`, `context_snapshot.json`, `transcripts/<node>.jsonl` per node (full audit trail) — written incrementally as the run progresses (not only flushed at the end), which is what makes both self-healing retries and the live dashboard possible.

**Example playbooks** proving the reusability story:
1. `web_recon_and_vuln_scan.yaml` — the flagship full chain (recon → content discovery + a parallel tech-fingerprint branch → vuln scan → validate → triage → report), exercising concurrent generations.
2. `quick_headers_and_tls_check.yaml` — a 2-node, low-risk, no-new-code playbook (still gated, since it makes live requests).
3. `auth_bypass_focused.yaml` — recon → two parallel branches (`session_analysis`, `idor_probe`, same node type with different `prompt_overrides`/`params`) → triage → report; proves branching/concurrency and that new behavior often needs zero new Python.

## Phased Build Order

0. Scaffolding: `pyproject.toml` (Python 3.11+, own venv), package skeleton, `core/errors.py`.
1. DAG engine + `FakeNode`s: `playbook.py`, `dag.py`, `node_base.py`, `context.py`, `registry.py`, `engine.py` — fully unit-tested (topo order, cycles, diamond branches, retry/timeout/on_failure policies) before any LLM/tool code exists.
2. One real tool + one real LLM node: `llm/base.py` + `anthropic_client.py`, `tools/base.py` + `sandbox.py` + `http_tool.py` (no external binary needed), `agents/agent_node.py`, and `header_tls_agent` end-to-end against a real target.
3. Safety gate: `core/scope.py`, `nodes/authorization_gate.py`, DAG edge injection, CLI `--authorized`/`--scope-file`, per-tool-call scope check — built *before* adding any tool with real attack surface.
4. Remaining MVP tools/nodes: `port_scan_tool`, `content_discovery_tool`, `nuclei_tool` (Docker-backed), `recon_agent`, `content_discovery_agent`, `vuln_scan_agent`.
5. Validate + triage + report: `report/schema.py` (incl. `validated`/`validation_evidence`), `nodes/validate.py`, `nodes/triage.py`, `nodes/report.py`, `report.md.j2` (validated vs. unconfirmed sections). Ship `web_recon_and_vuln_scan.yaml` as the first complete end-to-end playbook.
6. CLI polish + run manager: `run_manager.py` (incremental flush, not end-of-run-only), full `cli.py`.
7. Live dashboard: `dashboard/server.py` + `dashboard.html.j2`, `--dashboard` flag on `run` and the standalone `view` command — built after run_manager writes incrementally, since the dashboard is just a consumer of that same log/transcript stream.
8. Prove reusability (treat as an acceptance test): add `quick_headers_and_tls_check.yaml` and `auth_bypass_focused.yaml` with zero edits to `core/`.
9. Testing hardening + docs: fill unit test gaps, opt-in Juice Shop integration smoke test, `docs/*`, `examples/custom_playbook_example/` walking through an out-of-tree node via `entry_points`.

## Verification

- Unit tests require no API key or Docker: DAG/playbook parsing and validation, engine behavior via `FakeNode` (concurrency, retry, timeout, all three `on_failure` policies), `AuthorizationScope` matching, `AgentNode`'s tool-use loop against a scripted `FakeLLMClient` (including asserting scope violations never reach a real tool call), tool param validation rejecting injection attempts, and report rendering from a canned `FindingsDocument`.
- `pentestdag run <url> --dry-run` builds/validates the full DAG (including gate injection) and prints the execution plan with zero LLM/tool calls — usable as a CI check on any playbook, including third-party ones.
- One opt-in integration smoke test (`PENTESTDAG_INTEGRATION=1`, needs Docker + a real `ANTHROPIC_API_KEY`): run `quick_headers_and_tls_check.yaml` against a local OWASP Juice Shop container, assert the run completes and `findings.json`/`report.md` are produced — kept manual/nightly, not on every commit, given cost and flakiness.
- Manual end-to-end check after Phase 5: run `web_recon_and_vuln_scan.yaml` against an authorized local/test target and confirm `report.md` reads as a coherent pentest report with real, non-hallucinated findings tied to evidence in the transcripts, and that unconfirmed findings are visibly distinguished from validated ones.
- Manual check after Phase 7: start a run with `--dashboard`, confirm node status updates and findings appear in the browser while the scan is still in progress (not just after it finishes), then confirm `pentestdag view <run_dir>` renders the same view read-only against a completed run.

## Self-Correction (Error Recovery)

In-run only (no cross-run/persistent memory) — the agent diagnoses and works through an error it hits *during* a scan, rather than blindly retrying the identical action or hard-failing the node. This refines three pieces already named above: `agents/agent_node.py`, `tools/base.py`, `core/engine.py`.

1. **Tool-call level** — every failing `ToolResult` carries a structured `error_category` (`validation_error`, `timeout`, `connection_error`, `out_of_scope`, `parse_error`, `target_error`), not just a bare string. The shared system prompt instructs the agent to diagnose the category/cause before retrying. `AgentNode` tracks `hash(tool_name, args)` for calls that already failed in this node's run; an identical repeat is intercepted (not re-executed) and answered with a corrective message forcing a different approach. This is also what makes "agent writes a PoC script, script throws, agent reads the traceback and fixes it" work — the traceback is just tool output fed back into the same loop, no special-casing needed.
2. **Structured-output level** — if the model's `finish` call fails `Finding`/`NodeResult` pydantic validation, the loop does not hard-fail the node; it feeds the validation error back as a corrective message and lets the model call `finish` again, bounded by `max_iterations`.
3. **Node-attempt level (self-healing retry)** — `NodeSpec.retry` no longer means a blind identical restart. On a caught exception/timeout, the Engine records a compact failure summary (exception + last few transcript turns) into `ExecutionContext`; the next attempt's prompt includes that summary so the retry is informed by what went wrong, not a repeat of the same mistake. Still hard-bounded by `retry`/`timeout_seconds`/`max_iterations`; once retries are exhausted the existing `on_failure` policy applies unchanged.

Explicitly out of scope: no persistent/cross-run memory, no new dependency, no playbook YAML schema change, no weakening of the authorization/scope gate (scope violations remain hard errors the agent must not work around).

**Verification additions:** `tests/unit/test_agent_node_mocked_llm.py` gets cases for (a) an identical repeated failing tool call being intercepted rather than re-executed, (b) an invalid `finish` payload followed by a valid one still succeeding, (c) a node that never converges failing cleanly at `max_iterations`. `tests/unit/test_engine_fake_nodes.py` gets a case asserting a second attempt's prompt includes the first attempt's recorded failure summary, and that `on_failure` policy still applies once `retry` is exhausted.

## PoC Validation

Candidate findings get re-attempted for real before they reach the report, not reported on first suspicion — this is what closes the trust gap with Strix's "validated PoCs, not static false positives" claim.

- **New node**: `validate_agent` (`nodes/validate.py`), an `AgentNode` like any other, inserted as `depends_on: [vuln_scan]` with `triage` then depending on `validate` instead of `vuln_scan` directly. Tools: `http_request`, `python_sandbox` (it needs to actually re-issue the request or re-run the PoC, not just re-read prior evidence) — same sandboxing and scope-check rules as every other tool.
- **Contract**: for each candidate `Finding` it receives, it attempts to reproduce the effect described (replay the request, confirm the payload fires, check the response actually shows what was claimed) and re-emits the finding with `validated: bool` and `validation_evidence: str` set — evidence here is the *fresh* request/response or script output, not a restatement of the original claim. A finding it can't reproduce is kept, not discarded, but marked `validated: false` with a note — losing a true positive because validation flaked is worse than shipping an extra unconfirmed one.
- **Schema change**: `report/schema.py`'s `Finding` gains `validated: bool` and `validation_evidence: str | None`. `report.md.j2` renders two sections — validated findings first, unconfirmed candidates after, clearly labeled — so a reader never mistakes one for the other.
- **Playbook impact**: any playbook wanting this behavior adds one node (`validate`) between its scanning stage(s) and `triage`; playbooks that skip it (e.g. `quick_headers_and_tls_check.yaml`, which has nothing worth actively exploiting) are unaffected — `triage_agent` treats an absent `validated` field as `unconfirmed` when rendering.

## Live Dashboard

A local, read-only view of a run in progress — built entirely on files the engine already writes, no change to how nodes execute.

- **New package**: `pentestdag/dashboard/`. `server.py` is a small FastAPI app: one route serves `dashboard.html.j2` (DAG diagram-ish node list with live status pills — pending/running/completed/failed/skipped — plus a findings feed), one route is a Server-Sent-Events endpoint that tails the target run directory's `run_log.jsonl` and streams new lines as they're appended, so the page updates without polling or a build step (plain JS `EventSource`, no bundler).
- **Prerequisite**: `run_manager.py` must flush `run_log.jsonl` (and `context_snapshot.json`) after each node event rather than buffering until the run ends — already implied by the approved plan's auditability goal, but calling it out explicitly here since the dashboard depends on it.
- **CLI surface**: `pentestdag run <url> --playbook <file> --dashboard` starts the server on a local port (default `127.0.0.1:8787`) alongside the run and prints the URL; `pentestdag view <run_dir>` starts the same server read-only against a run directory with no active engine attached (past run, or a currently-running one from another process) — one server implementation, two entry points.
- **New dependency**: `fastapi` + `uvicorn` (small, no frontend build tooling — consistent with the project's lightweight-dependency stance elsewhere).
- **Out of scope for this pass**: steering (injecting instructions into a live run from the dashboard) and multi-run history browsing — both natural follow-ons once the read-only view exists, not required to close the Tier-1 gap.
