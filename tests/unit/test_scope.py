from datetime import datetime, timezone
from pathlib import Path

import pytest

from pentestdag.core.errors import ScopeFileError
from pentestdag.core.scope import AuthorizationScope, ScopeTarget


def _scope(**targets_kwargs) -> AuthorizationScope:
    return AuthorizationScope(
        authorized_by="alice",
        authorized_at=datetime.now(timezone.utc),
        targets=[ScopeTarget(**targets_kwargs)],
    )


def test_exact_host_match() -> None:
    scope = _scope(host="example.com")
    assert scope.is_in_scope("example.com")
    assert not scope.is_in_scope("other.com")


def test_case_insensitive_and_trailing_dot() -> None:
    scope = _scope(host="Example.com")
    assert scope.is_in_scope("example.com.")
    assert scope.is_in_scope("EXAMPLE.COM")


def test_subdomain_not_in_scope_by_default() -> None:
    scope = _scope(host="example.com")
    assert not scope.is_in_scope("sub.example.com")


def test_subdomain_in_scope_when_included() -> None:
    scope = _scope(host="example.com", include_subdomains=True)
    assert scope.is_in_scope("sub.example.com")
    assert scope.is_in_scope("deep.sub.example.com")
    assert scope.is_in_scope("example.com")  # the target itself still matches
    assert not scope.is_in_scope("notexample.com")


def test_for_single_host() -> None:
    scope = AuthorizationScope.for_single_host("example.com", authorized_by="cli-interactive")
    assert scope.is_in_scope("example.com")
    assert scope.authorized_by == "cli-interactive"
    assert len(scope.targets) == 1


def test_from_file_valid(tmp_path: Path) -> None:
    path = tmp_path / "scope.yaml"
    path.write_text(
        """
        authorized_by: alice
        authorized_at: 2026-01-01T00:00:00Z
        targets:
          - host: example.com
            include_subdomains: true
        notes: pentest engagement 123
        """
    )
    scope = AuthorizationScope.from_file(path)
    assert scope.authorized_by == "alice"
    assert scope.is_in_scope("api.example.com")
    assert scope.notes == "pentest engagement 123"


def test_from_file_missing_raises_scope_file_error(tmp_path: Path) -> None:
    with pytest.raises(ScopeFileError):
        AuthorizationScope.from_file(tmp_path / "nope.yaml")


def test_from_file_invalid_yaml_raises(tmp_path: Path) -> None:
    path = tmp_path / "scope.yaml"
    path.write_text("authorized_by: [unterminated")
    with pytest.raises(ScopeFileError):
        AuthorizationScope.from_file(path)


def test_from_file_missing_required_field_raises(tmp_path: Path) -> None:
    path = tmp_path / "scope.yaml"
    path.write_text("authorized_by: alice\n")
    with pytest.raises(ScopeFileError):
        AuthorizationScope.from_file(path)


def test_from_file_empty_targets_raises(tmp_path: Path) -> None:
    path = tmp_path / "scope.yaml"
    path.write_text(
        "authorized_by: alice\nauthorized_at: 2026-01-01T00:00:00Z\ntargets: []\n"
    )
    with pytest.raises(ScopeFileError):
        AuthorizationScope.from_file(path)
