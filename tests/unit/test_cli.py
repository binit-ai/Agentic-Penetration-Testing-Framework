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
