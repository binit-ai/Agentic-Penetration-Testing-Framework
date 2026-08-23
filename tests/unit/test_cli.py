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
