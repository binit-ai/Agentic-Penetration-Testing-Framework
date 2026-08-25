from pentestdag.agents.prompts import build_system_prompt
from pentestdag.core.node_base import NodeResult, NodeStatus


def test_findings_from_upstream_appear_in_prompt() -> None:
    # Regression test: an earlier version of _format_upstream only surfaced
    # summary/artifacts, never `findings` — which left validate_agent and
    # triage_agent with no way to see the candidate findings they exist to
    # act on.
    upstream = {
        "vuln_scan": NodeResult(
            status=NodeStatus.COMPLETED,
            summary="found 2 candidates",
            findings=[{"title": "Reflected XSS"}, {"title": "Open redirect"}],
        )
    }
    prompt = build_system_prompt(
        phase_instructions="validate each finding", tool_names=["http_request"], upstream=upstream
    )
    assert "Reflected XSS" in prompt
    assert "Open redirect" in prompt


def test_no_upstream_findings_shows_none() -> None:
    upstream = {"recon": NodeResult(status=NodeStatus.COMPLETED, summary="recon done")}
    prompt = build_system_prompt(phase_instructions="x", tool_names=[], upstream=upstream)
    # "findings:" alone also matches the static OUTPUT_CONTRACT text
    # describing finish()'s schema; the per-node line _format_upstream
    # would emit is two-space indented and distinct from that.
    assert "  findings: " not in prompt


def test_empty_upstream_shows_none_marker() -> None:
    prompt = build_system_prompt(phase_instructions="x", tool_names=[], upstream={})
    assert "(none)" in prompt


def test_no_scope_configured_warns_in_prompt() -> None:
    prompt = build_system_prompt(phase_instructions="x", tool_names=[], upstream={}, scope=None)
    assert "No scope is configured" in prompt


def test_scope_configured_is_noted() -> None:
    prompt = build_system_prompt(phase_instructions="x", tool_names=[], upstream={}, scope=object())
    assert "A scope is configured" in prompt


def test_phase_instructions_included() -> None:
    prompt = build_system_prompt(phase_instructions="do the recon thing", tool_names=[], upstream={})
    assert "do the recon thing" in prompt


def test_no_tools_message() -> None:
    prompt = build_system_prompt(phase_instructions="x", tool_names=[], upstream={})
    assert "call finish immediately" in prompt


def test_target_url_included_when_set() -> None:
    prompt = build_system_prompt(
        phase_instructions="x", tool_names=[], upstream={}, target_url="https://example.com/"
    )
    assert "Target URL for this run: https://example.com/" in prompt


def test_no_target_url_gets_explicit_fallback_note() -> None:
    # Regression test: the first active node in a playbook has nothing
    # upstream to infer a target from, so this fallback must say something
    # actionable rather than silently omitting the target entirely.
    prompt = build_system_prompt(phase_instructions="x", tool_names=[], upstream={}, target_url=None)
    assert "No explicit target URL" in prompt
    assert "infer the target from upstream artifacts" in prompt
