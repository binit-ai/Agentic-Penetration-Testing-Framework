# Safety: the authorization/scope gate

This tool executes active scans and, in principle, exploitation attempts
against real targets. The authorization gate is **mandatory and
structural** — a playbook cannot construct a graph that runs an active
node unguarded, and it's enforced at three independent layers so that no
single missing check leaves a gap.

## Layer 1: the CLI

`pentestdag run <url> --playbook <file>` refuses to start without one of:

- `--authorized` — interactive. You must type the target hostname back to
  confirm; this can't be passed unattended (a script can't "accidentally"
  supply the right answer to a prompt it isn't expecting).
- `--scope-file <file>` — headless/CI. No prompt; the file itself is the
  authorization record.

`--dry-run` is the one exception: it builds and validates the DAG (types
resolve, no cycles, the gate gets injected) and prints the execution plan
with zero LLM/tool calls, so it's safe to run as a CI check on arbitrary
(including third-party) playbooks without any authorization at all —
nothing it does can touch a real target.

### Scope file format

```yaml
authorized_by: alice
authorized_at: 2026-01-01T00:00:00Z
targets:
  - host: example.com
    include_subdomains: true   # optional, default false
notes: engagement ticket #123   # optional, freeform
```

`AuthorizationScope.is_in_scope(host)` matches case-insensitively and
ignores a trailing dot; a target without `include_subdomains` matches only
that exact host, not `api.example.com`.

## Layer 2: DAG construction

`core/dag.py`'s `ExecutionDAG` injects a synthetic `authorization_gate`
node — not something a playbook declares — with an edge to every node
whose `active` field is `true` (the default). The gate node itself
(`nodes/authorization_gate.py`) is deterministic: it fails
(`on_failure="halt"`, hard-coded, not overridable from YAML) unless a real
`AuthorizationScope` is present on the run's `ExecutionContext`. A playbook
author cannot opt an active node out of this — there's no field for it.

## Layer 3: every tool call

`tools/base.py`'s `call_tool` re-checks the target before *every* network-
touching tool call, not just once at the start of a node or a run. This
matters specifically because an agent can be redirected or pivot mid-run —
a discovered subdomain, an open redirect, an SSRF payload — and each of
those is a fresh host that needs its own scope check, not inherited
authorization from wherever the node started. `http_tool.py` deliberately
never auto-follows redirects for the same reason: a `Location` header
pointing off-scope must go through its own scope-checked tool call, not be
fetched transparently.

**Fails closed by default**: if `context.scope` is `None` or doesn't have
an `is_in_scope` method, every network-touching tool call is refused. A
context with no scope configured denies by default rather than allowing —
this held true even in early development phases, before
`core.scope.AuthorizationScope` existed at all (see `tools/base.py`'s
module docstring).

## Self-correction never overrides scope

The retry/self-diagnosis logic described in PLAN.md's "Self-Correction"
section (an agent adjusting after a failed tool call) explicitly does not
apply to scope violations: `ScopeViolationError`/`OUT_OF_SCOPE` is always a
hard stop the agent is instructed to report and move past, never something
to "work around" with a different approach. Retrying past a scope refusal
would defeat the entire point of the gate.

## Known gaps (not silently glossed over)

- **`python_sandbox`'s `expected_host` is declared, not enforced.** The
  tool call itself is scope-checked against the host the calling agent
  *says* it will touch, but nothing inspects or restricts what the
  sandboxed script's own network calls actually reach. Closing this fully
  would need network-level enforcement (a DNS/egress-filtering proxy
  sidecar) — out of scope for now, flagged here and in the tool's own
  docstring rather than presented as a stronger guarantee than it is.
- **No cross-run authorization persistence or revocation.** A scope is
  good for exactly one run; there's no "authorized until" expiry or a way
  to revoke mid-run beyond killing the process.

## In development

This project's own tests and manual verification only ever targeted hosts
with explicit, standing permission for exactly this purpose:
`scanme.nmap.org` (Nmap Project's own public test target — see its
homepage) for `nmap`/`nuclei`, and locally-run containers (OWASP Juice
Shop) for anything else. Never point this tool at a host you don't have
explicit authorization to test.
