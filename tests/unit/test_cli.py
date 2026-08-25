from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from pentestdag.cli import app, resolve_scope
from pentestdag.core.scope import AuthorizationScope

runner = CliRunner()

_SCOPE_YAML = "authorized_by: alice\nauthorized_at: 2026-01-01T00:00:00Z\ntargets:\n  - host: example.com\n"


def test_no_flags_refuses() -> None:
    with pytest.raises(typer.Exit):
        resolve_scope("https://example.com/path", authorized=False, scope_file=None)


def test_unparseable_url_refuses() -> None:
    with pytest.raises(typer.Exit):
        resolve_scope("not a url", authorized=True, scope_file=None)


def test_scope_file_is_loaded(tmp_path) -> None:
    path = tmp_path / "scope.yaml"
    path.write_text(_SCOPE_YAML)
    scope = resolve_scope("https://example.com/path", authorized=False, scope_file=path)
    assert isinstance(scope, AuthorizationScope)
    assert scope.is_in_scope("example.com")


def test_scope_file_missing_refuses(tmp_path) -> None:
    with pytest.raises(typer.Exit):
        resolve_scope("https://example.com", authorized=False, scope_file=tmp_path / "nope.yaml")


def test_authorized_matching_hostname_succeeds(monkeypatch) -> None:
    monkeypatch.setattr("pentestdag.cli.typer.prompt", lambda *_a, **_k: "example.com")
    scope = resolve_scope("https://example.com/x", authorized=True, scope_file=None)
    assert scope.is_in_scope("example.com")
    assert scope.authorized_by == "cli-interactive"


def test_authorized_mismatched_hostname_refuses(monkeypatch) -> None:
    monkeypatch.setattr("pentestdag.cli.typer.prompt", lambda *_a, **_k: "not-example.com")
    with pytest.raises(typer.Exit):
        resolve_scope("https://example.com/x", authorized=True, scope_file=None)


def test_run_command_refuses_without_authorization(tmp_path) -> None:
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    active: false\n")

    result = runner.invoke(app, ["run", "https://example.com", "--playbook", str(playbook_path)])

    assert result.exit_code == 1
    assert "Refusing to start" in result.output


def test_run_command_reaches_api_key_check_with_scope_file(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text(
        "name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    tools: [http_request]\n    active: false\n"
    )
    scope_path = tmp_path / "scope.yaml"
    scope_path.write_text(_SCOPE_YAML)

    result = runner.invoke(
        app,
        ["run", "https://example.com", "--playbook", str(playbook_path), "--scope-file", str(scope_path)],
    )

    assert result.exit_code == 1
    assert "ANTHROPIC_API_KEY" in result.output


def test_run_command_reports_invalid_playbook(tmp_path) -> None:
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: not_a_registered_type\n    active: false\n")
    scope_path = tmp_path / "scope.yaml"
    scope_path.write_text(_SCOPE_YAML)

    result = runner.invoke(
        app,
        ["run", "https://example.com", "--playbook", str(playbook_path), "--scope-file", str(scope_path)],
    )

    assert result.exit_code == 1
    assert "unknown node type" in result.output


def test_dry_run_requires_no_authorization(tmp_path) -> None:
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text(
        "name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    tools: [http_request]\n    active: true\n"
    )

    result = runner.invoke(app, ["run", "https://example.com", "--playbook", str(playbook_path), "--dry-run"])

    assert result.exit_code == 0
    assert "Refusing to start" not in result.output
    assert "Execution plan for 't'" in result.output
    assert "authorization_gate" in result.output
    assert "a (header_tls_agent, active)" in result.output


def test_dry_run_reports_invalid_playbook(tmp_path) -> None:
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: nope\n    active: false\n")

    result = runner.invoke(app, ["run", "https://example.com", "--playbook", str(playbook_path), "--dry-run"])

    assert result.exit_code == 1
    assert "unknown node type" in result.output


def test_set_overrides_node_param(tmp_path) -> None:
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    active: false\n")

    result = runner.invoke(
        app,
        [
            "run", "https://example.com", "--playbook", str(playbook_path),
            "--set", "a.model=claude-haiku-4-5",
            "--dry-run",
        ],
    )

    assert result.exit_code == 0
    assert "Execution plan" in result.output


def test_set_with_malformed_override_refuses(tmp_path) -> None:
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    active: false\n")

    result = runner.invoke(
        app,
        ["run", "https://example.com", "--playbook", str(playbook_path), "--set", "not-a-kv", "--dry-run"],
    )

    assert result.exit_code == 1
    assert "NODE_ID.PARAM=VALUE" in result.output


def test_set_with_unknown_node_id_refuses(tmp_path) -> None:
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    active: false\n")

    result = runner.invoke(
        app,
        ["run", "https://example.com", "--playbook", str(playbook_path), "--set", "ghost.model=x", "--dry-run"],
    )

    assert result.exit_code == 1
    assert "unknown node id" in result.output


def test_validate_playbook_success(tmp_path) -> None:
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    active: false\n")

    result = runner.invoke(app, ["validate-playbook", str(playbook_path)])

    assert result.exit_code == 0
    assert "is valid" in result.output


def test_validate_playbook_failure(tmp_path) -> None:
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: nope\n    active: false\n")

    result = runner.invoke(app, ["validate-playbook", str(playbook_path)])

    assert result.exit_code == 1
    assert "Invalid playbook" in result.output


def test_list_playbooks_includes_shipped_example() -> None:
    result = runner.invoke(app, ["list-playbooks"])
    assert result.exit_code == 0
    assert "web_recon_and_vuln_scan" in result.output


def test_list_nodes_includes_builtin_types() -> None:
    result = runner.invoke(app, ["list-nodes"])
    assert result.exit_code == 0
    for name in ["recon_agent", "triage_agent", "report_node", "authorization_gate"]:
        assert name in result.output


def test_list_tools_includes_builtin_tools() -> None:
    result = runner.invoke(app, ["list-tools"])
    assert result.exit_code == 0
    for name in ["http_request", "port_scan", "nuclei_scan", "python_sandbox"]:
        assert name in result.output


def test_view_reports_friendly_error_without_dashboard_deps(tmp_path, monkeypatch) -> None:
    # Simulates `pip install -e .` without the `[dashboard]` extra, without
    # actually needing to uninstall anything in this dev environment.
    monkeypatch.setitem(__import__("sys").modules, "uvicorn", None)
    result = runner.invoke(app, ["view", str(tmp_path)])
    assert result.exit_code == 1
    assert "dashboard" in result.output.lower()
    assert "pip install" in result.output


def test_start_dashboard_reports_friendly_error_without_dashboard_deps(monkeypatch) -> None:
    from pentestdag.cli import _start_dashboard

    monkeypatch.setitem(__import__("sys").modules, "uvicorn", None)
    with pytest.raises(typer.Exit):
        _start_dashboard(Path("/tmp/does-not-matter"), 8787)


def test_run_command_threads_url_into_context_as_target_url(tmp_path, monkeypatch) -> None:
    # Regression test for a real gap: without this wiring, the first active
    # node in a playbook has no way to learn what URL to actually test.
    import pentestdag.cli as cli_module
    from pentestdag.core.engine import RunResult
    from pentestdag.core.node_base import NodeStatus

    captured = {}

    class FakeLLMClient:
        pass

    class FakeEngine:
        def __init__(self, dag, context):
            captured["target_url"] = context.target_url

        async def run(self):
            return RunResult(statuses={"a": NodeStatus.COMPLETED}, node_results={})

    # Without this, the real make_run_dir() writes a timestamped directory
    # under ./runs/ in the repo root on every test run.
    fake_run_dir = tmp_path / "run"
    fake_run_dir.mkdir()

    monkeypatch.setattr(cli_module, "AnthropicLLMClient", lambda: FakeLLMClient())
    monkeypatch.setattr(cli_module, "Engine", FakeEngine)
    monkeypatch.setattr(cli_module, "make_run_dir", lambda target: fake_run_dir)

    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    active: false\n")
    scope_path = tmp_path / "scope.yaml"
    scope_path.write_text(_SCOPE_YAML)

    result = runner.invoke(
        cli_module.app,
        ["run", "https://example.com/path", "--playbook", str(playbook_path), "--scope-file", str(scope_path)],
    )

    assert result.exit_code == 0, result.output
    assert captured["target_url"] == "https://example.com/path"


def test_run_command_exits_nonzero_when_a_node_fails_without_halting(tmp_path, monkeypatch) -> None:
    # Regression test for a real bug: on_failure=skip_downstream (the
    # default) lets a run finish without `halted=True` even when a node
    # produced nothing real (e.g. every LLM call failed on insufficient API
    # credits). That must never be reported as "Run complete" / exit 0.
    import pentestdag.cli as cli_module
    from pentestdag.core.engine import RunResult
    from pentestdag.core.node_base import NodeResult, NodeStatus

    class FakeLLMClient:
        pass

    class FakeEngine:
        def __init__(self, dag, context):
            pass

        async def run(self):
            return RunResult(
                statuses={"a": NodeStatus.FAILED, "report": NodeStatus.SKIPPED},
                node_results={"a": NodeResult(status=NodeStatus.FAILED, error="RateLimitError: insufficient_quota")},
                halted=False,
            )

    fake_run_dir = tmp_path / "run"
    fake_run_dir.mkdir()
    monkeypatch.setattr(cli_module, "AnthropicLLMClient", lambda: FakeLLMClient())
    monkeypatch.setattr(cli_module, "Engine", FakeEngine)
    monkeypatch.setattr(cli_module, "make_run_dir", lambda target: fake_run_dir)

    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text(
        "name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    active: false\n"
        "  - id: report\n    type: report_node\n    active: false\n    depends_on: [a]\n"
    )
    scope_path = tmp_path / "scope.yaml"
    scope_path.write_text(_SCOPE_YAML)

    result = runner.invoke(
        cli_module.app,
        ["run", "https://example.com", "--playbook", str(playbook_path), "--scope-file", str(scope_path)],
    )

    assert result.exit_code == 1, result.output
    assert "failed" in result.output.lower()
    assert "insufficient_quota" in result.output
    assert "Run complete" not in result.output


def test_invalid_provider_refuses(tmp_path) -> None:
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    active: false\n")

    result = runner.invoke(
        app, ["run", "https://example.com", "--playbook", str(playbook_path), "--provider", "bogus", "--dry-run"]
    )

    assert result.exit_code == 1
    assert "must be 'anthropic' or 'openai'" in result.output


def test_openai_provider_without_model_refuses(tmp_path) -> None:
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    active: false\n")
    scope_path = tmp_path / "scope.yaml"
    scope_path.write_text(_SCOPE_YAML)

    result = runner.invoke(
        app,
        [
            "run", "https://example.com", "--playbook", str(playbook_path),
            "--scope-file", str(scope_path), "--provider", "openai",
        ],
    )

    assert result.exit_code == 1
    assert "--model is required" in result.output


def test_openai_provider_missing_custom_api_key_env_names_it(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    active: false\n")
    scope_path = tmp_path / "scope.yaml"
    scope_path.write_text(_SCOPE_YAML)

    result = runner.invoke(
        app,
        [
            "run", "https://example.com", "--playbook", str(playbook_path),
            "--scope-file", str(scope_path), "--provider", "openai",
            "--model", "grok-4.6", "--api-key-env", "XAI_API_KEY",
        ],
    )

    assert result.exit_code == 1
    assert "XAI_API_KEY" in result.output


def test_openai_provider_reaches_engine_with_grok_style_config(tmp_path, monkeypatch) -> None:
    # Simulates the exact Grok setup: --provider openai, a custom base_url,
    # a custom api_key_env, and an explicit --model.
    import pentestdag.cli as cli_module
    from pentestdag.core.engine import RunResult
    from pentestdag.core.node_base import NodeStatus

    monkeypatch.setenv("XAI_API_KEY", "grok-test-key")
    captured = {}

    class FakeEngine:
        def __init__(self, dag, context):
            captured["default_model"] = context.default_model
            captured["llm_client_type"] = type(context.llm_client).__name__

        async def run(self):
            return RunResult(statuses={"a": NodeStatus.COMPLETED}, node_results={})

    fake_run_dir = tmp_path / "run"
    fake_run_dir.mkdir()
    monkeypatch.setattr(cli_module, "Engine", FakeEngine)
    monkeypatch.setattr(cli_module, "make_run_dir", lambda target: fake_run_dir)

    playbook_path = tmp_path / "pb.yaml"
    playbook_path.write_text("name: t\nnodes:\n  - id: a\n    type: header_tls_agent\n    active: false\n")
    scope_path = tmp_path / "scope.yaml"
    scope_path.write_text(_SCOPE_YAML)

    result = runner.invoke(
        app,
        [
            "run", "https://example.com", "--playbook", str(playbook_path),
            "--scope-file", str(scope_path), "--provider", "openai",
            "--base-url", "https://api.x.ai/v1", "--api-key-env", "XAI_API_KEY",
            "--model", "grok-4.6",
        ],
    )

    assert result.exit_code == 0, result.output
    assert captured["default_model"] == "grok-4.6"
    assert captured["llm_client_type"] == "OpenAICompatibleLLMClient"
