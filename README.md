# pentestdag

A DAG-based, LLM-agentic pentesting tool. Takes a URL and a YAML **playbook**,
runs a graph of Claude tool-use agents (recon → content discovery → vuln scan
→ validate → triage → report), and produces a findings report. Swapping
pentesting *methodology* means writing a new playbook, not editing the core
engine.

See [`PLAN.md`](./PLAN.md) for the full architecture, design rationale, and
phased build order this project follows.

## Status

Early scaffolding (Phase 0 of the build order in `PLAN.md`). Not yet
functional.

## Setup

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env   # then fill in ANTHROPIC_API_KEY
```

## Safety

This tool executes active scans and exploitation attempts against real
targets. It has a mandatory, non-skippable authorization/scope gate built
into the engine — see the "Mandatory authorization gate" section of
`PLAN.md`. Only ever run it against targets you are authorized to test.
