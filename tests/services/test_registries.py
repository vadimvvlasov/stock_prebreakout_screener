import pytest

from screener.services.errors import (
    DuplicateRegistrationError,
    ExecutionModelNotFoundError,
    RuleVersionNotFoundError,
    SyntheticEntryError,
)
from screener.services.registries import (
    ExecutionModelRegistry,
    ExecutionModelVersion,
    RuleSetRegistry,
    RuleSetVersion,
)


def test_new_rule_registry_is_empty_and_lookup_raises_coded_error():
    with pytest.raises(RuleVersionNotFoundError) as caught:
        RuleSetRegistry().get("any")
    assert caught.value.code == "RULE_VERSION_NOT_FOUND"


def test_new_execution_registry_is_empty_and_lookup_raises_coded_error():
    with pytest.raises(ExecutionModelNotFoundError) as caught:
        ExecutionModelRegistry().get("any")
    assert caught.value.code == "EXECUTION_MODEL_NOT_FOUND"


def test_registered_entry_is_found():
    registry = RuleSetRegistry()
    registry.register("v1", RuleSetVersion("v1"))
    assert registry.get("v1") == RuleSetVersion("v1")
    assert "v1" in registry


def test_registering_same_id_twice_raises_and_keeps_first():
    registry = ExecutionModelRegistry()
    first = ExecutionModelVersion("m1")
    registry.register("m1", first)
    with pytest.raises(DuplicateRegistrationError):
        registry.register("m1", ExecutionModelVersion("m1"))
    assert registry.get("m1") is first


def test_error_messages_do_not_echo_the_requested_id():
    with pytest.raises(RuleVersionNotFoundError) as caught:
        RuleSetRegistry().get("secret-id")
    assert "secret-id" not in str(caught.value)


@pytest.mark.parametrize(
    ("registry", "entry"),
    [
        (RuleSetRegistry(), RuleSetVersion("s1", synthetic=True)),
        (ExecutionModelRegistry(), ExecutionModelVersion("s1", synthetic=True)),
    ],
)
def test_production_registries_refuse_synthetic_entries(registry, entry):
    with pytest.raises(SyntheticEntryError):
        registry.register("s1", entry)
    assert "s1" not in registry


def test_test_support_registries_accept_synthetic_entries():
    from tests.support.services import SYNTHETIC_RULES, synthetic_rule_sets

    assert synthetic_rule_sets().get(SYNTHETIC_RULES).synthetic is True
