import pytest

from pentestdag.core import registry
from pentestdag.core.errors import PlaybookValidationError
from tests.unit.test_node_base import FakeNode


@pytest.fixture(autouse=True)
def _clean_registry():
    registry._reset_for_tests()
    yield
    registry._reset_for_tests()


def test_register_and_resolve() -> None:
    registry.register_node("fake")(FakeNode)
    assert registry.get_node_class("fake") is FakeNode
    assert "fake" in registry.known_types()


def test_unknown_type_raises_playbook_validation_error() -> None:
    with pytest.raises(PlaybookValidationError, match="unknown node type"):
        registry.get_node_class("does_not_exist")


def test_reregistering_same_class_under_same_name_is_noop() -> None:
    registry.register_node("fake")(FakeNode)
    registry.register_node("fake")(FakeNode)  # should not raise
    assert registry.get_node_class("fake") is FakeNode


def test_registering_different_class_under_taken_name_raises() -> None:
    class OtherNode(FakeNode):
        pass

    registry.register_node("fake")(FakeNode)
    with pytest.raises(ValueError, match="already registered"):
        registry.register_node("fake")(OtherNode)
