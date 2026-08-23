from pathlib import Path

import pytest

from pentestdag.core.errors import PlaybookValidationError
from pentestdag.core.playbook import Playbook


def _write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "playbook.yaml"
    p.write_text(text)
    return p


def test_loads_minimal_valid_playbook(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
        name: minimal
        nodes:
          - id: only_node
            type: header_tls_agent
        """,
    )
    playbook = Playbook.from_yaml(path)
    assert playbook.name == "minimal"
    assert len(playbook.nodes) == 1
    node = playbook.nodes[0]
    assert node.id == "only_node"
    assert node.depends_on == []
    assert node.on_failure == "skip_downstream"
    assert node.active is True  # default


def test_defaults_are_sane(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
        name: defaults
        nodes:
          - id: n1
            type: some_type
        """,
    )
    node = Playbook.from_yaml(path).nodes[0]
    assert node.timeout_seconds == 300
    assert node.max_iterations == 15
    assert node.retry == 0
    assert node.tools == []
    assert node.params == {}
    assert node.prompt_overrides == {}


def test_chain_of_depends_on_parses(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
        name: chain
        nodes:
          - id: a
            type: t
          - id: b
            type: t
            depends_on: [a]
          - id: c
            type: t
            depends_on: [a, b]
        """,
    )
    playbook = Playbook.from_yaml(path)
    by_id = {n.id: n for n in playbook.nodes}
    assert by_id["c"].depends_on == ["a", "b"]


def test_missing_file_raises_playbook_validation_error(tmp_path: Path) -> None:
    with pytest.raises(PlaybookValidationError):
        Playbook.from_yaml(tmp_path / "nope.yaml")


def test_invalid_yaml_raises_playbook_validation_error(tmp_path: Path) -> None:
    path = _write(tmp_path, "name: [unterminated")
    with pytest.raises(PlaybookValidationError):
        Playbook.from_yaml(path)


def test_non_mapping_top_level_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, "- just\n- a\n- list\n")
    with pytest.raises(PlaybookValidationError):
        Playbook.from_yaml(path)


def test_missing_required_field_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, "name: no_nodes\n")
    with pytest.raises(PlaybookValidationError):
        Playbook.from_yaml(path)


def test_empty_nodes_list_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, "name: empty\nnodes: []\n")
    with pytest.raises(PlaybookValidationError):
        Playbook.from_yaml(path)


def test_duplicate_node_id_raises(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
        name: dupes
        nodes:
          - id: a
            type: t
          - id: a
            type: t
        """,
    )
    with pytest.raises(PlaybookValidationError, match="duplicate"):
        Playbook.from_yaml(path)


def test_unknown_depends_on_raises(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
        name: dangling
        nodes:
          - id: a
            type: t
            depends_on: [ghost]
        """,
    )
    with pytest.raises(PlaybookValidationError, match="unknown"):
        Playbook.from_yaml(path)


def test_self_dependency_raises(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
        name: self_dep
        nodes:
          - id: a
            type: t
            depends_on: [a]
        """,
    )
    with pytest.raises(PlaybookValidationError, match="itself"):
        Playbook.from_yaml(path)


def test_reserved_id_raises(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
        name: reserved
        nodes:
          - id: authorization_gate
            type: t
        """,
    )
    with pytest.raises(PlaybookValidationError, match="reserved"):
        Playbook.from_yaml(path)


def test_invalid_on_failure_value_raises(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
        name: bad_policy
        nodes:
          - id: a
            type: t
            on_failure: retry_forever
        """,
    )
    with pytest.raises(PlaybookValidationError):
        Playbook.from_yaml(path)
