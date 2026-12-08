"""Contract test: the OpenAPI export against ADR-016 (read from the ADR itself).

Adding, removing or renaming a field in the candidate item, the candidate
detail (with its nested blocks) or the run summary fails here until ADR-016 is
changed first. Provenance may carry exactly the additions listed in ADR-035.
"""

import json
import re
from pathlib import Path

import pytest

from screener.api.main import render_openapi
from screener.api.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
ADR_016 = (ROOT / "docs/decisions/ADR-016-screener-candidate-schema.md").read_text(encoding="utf-8")
# ADR-035: spec 11.1 fields added to the ADR-016 provenance block.
PROVENANCE_ADDITIONS = {
    "snapshot_hash", "provider_version", "universe_snapshot_id", "rule_set_version_id",
    "execution_model_version_id", "start_date", "end_date", "data_quality_summary",
}
PIT_ADDITIONS = {"status"}


def _blocks() -> list[dict]:
    return [json.loads(b) for b in re.findall(r"```json\n(.*?)```", ADR_016, re.DOTALL)]


def _block(key: str) -> dict:
    (found,) = [b for b in _blocks() if key in b]
    return found


@pytest.fixture(scope="module")
def schemas() -> dict:
    return json.loads(render_openapi(Settings()))["components"]["schemas"]


def _target(prop: dict) -> str | None:
    """The component a property points to (through anyOf/null and arrays)."""
    for option in prop.get("anyOf", [prop]):
        if "$ref" in option:
            return option["$ref"].rsplit("/", 1)[-1]
        if option.get("type") == "array" and "$ref" in option.get("items", {}):
            return option["items"]["$ref"].rsplit("/", 1)[-1]
    return None


def _props(schemas: dict, name: str) -> dict:
    return schemas[name]["properties"]


def _child(schemas: dict, name: str, field: str) -> str:
    target = _target(_props(schemas, name)[field])
    assert target is not None, f"{name}.{field} is not an object"
    return target


def _keys(example) -> set[str]:
    return set((example[0] if isinstance(example, list) else example).keys())


def test_candidate_list_item_matches_adr_016(schemas):
    assert set(_props(schemas, "CandidateItemOut")) == set(_block("score_total"))


def test_candidate_list_page_is_the_cursor_envelope(schemas):
    assert set(_props(schemas, "CandidatePageOut")) == {"items", "page"}
    assert set(_props(schemas, "PageInfo")) == {"limit", "next_cursor", "has_more"}


def test_candidate_detail_matches_adr_016(schemas):
    detail = _block("checks")
    assert set(_props(schemas, "CandidateDetailOut")) == set(_block("score_total")) | set(detail)


NESTED = [
    ("score", None),
    ("base", None),
    ("rising_lows", None),
    ("price_position", None),
    ("volatility", None),
    ("pullbacks", None),
    ("volume", None),
    ("relative_strength", None),
    ("corrections", None),
    ("score", "groups"),
    ("corrections", "benchmarks"),
]


@pytest.mark.parametrize(("field", "inner"), NESTED)
def test_nested_detail_blocks_match_adr_016(schemas, field, inner):
    example = _block("checks")[field]
    name = _child(schemas, "CandidateDetailOut", field)
    if inner is not None:
        example = example[inner]
        name = _child(schemas, name, inner)
    assert set(_props(schemas, name)) == _keys(example)


def test_correction_episode_matches_adr_016(schemas):
    example = _block("checks")["corrections"]["benchmarks"][0]["corrections"]
    bench = _child(schemas, _child(schemas, "CandidateDetailOut", "corrections"), "benchmarks")
    assert set(_props(schemas, _child(schemas, bench, "corrections"))) == _keys(example)


def test_check_matches_adr_016(schemas):
    check = _block("reason")
    assert set(_props(schemas, _child(schemas, "CandidateDetailOut", "checks"))) == set(check)


def test_run_summary_matches_adr_016(schemas):
    summary = _block("counts_by_state")
    assert set(_props(schemas, "ScreenerRunOut")) == set(summary)
    assert set(_props(schemas, "StateCountsOut")) == set(summary["counts_by_state"])
    assert set(_props(schemas, "SectorFacetOut")) == _keys(summary["facets"]["sectors"])


def test_provenance_is_adr_016_plus_listed_additions(schemas):
    provenance = _block("provider_id")
    assert set(_props(schemas, "ProvenanceOut")) == set(provenance) | PROVENANCE_ADDITIONS
    assert set(_props(schemas, "PitOut")) == set(provenance["pit"]) | PIT_ADDITIONS


def test_every_field_is_required_so_none_is_omitted(schemas):
    for name in ("CandidateItemOut", "CandidateDetailOut", "ProvenanceOut", "ScreenerRunOut"):
        assert set(schemas[name]["required"]) == set(_props(schemas, name)), name


def test_enums_match_adr_016(schemas):
    assert schemas["ResultState"]["enum"] == [
        "pre_breakout", "breakout_watch", "confirmed_breakout", "not_candidate",
    ]
    assert schemas["CheckStatus"]["enum"] == ["passed", "failed", "unknown", "not_applicable"]
    assert schemas["GroupStatus"]["enum"] == ["scored", "no_input", "redistributed"]
    assert schemas["BenchmarkRole"]["enum"] == ["spy", "sector", "industry"]
    assert schemas["BenchmarkStatus"]["enum"] == ["ok", "unavailable", "invalid", "insufficient"]
    assert schemas["ApiAdjustmentMode"]["enum"] == [
        "provider_native", "split_adjusted", "split_and_dividend_adjusted",
    ]
    assert schemas["ApiDataKind"]["enum"] == ["market", "synthetic"]


def _kind_table() -> dict[str, list[str]]:
    table = {}
    for kind in ("fraction", "multiple", "slope"):
        (row,) = [ln for ln in ADR_016.splitlines() if ln.strip().startswith(f"| {kind} |")]
        table[kind] = re.findall(r"`([a-z0-9_.\[\]]+)`", row.split("|")[3])
    return table


def _candidate_schemas(schemas: dict) -> list[str]:
    seen, todo = [], ["CandidateDetailOut"]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.append(name)
        for prop in schemas[name].get("properties", {}).values():
            target = _target(prop)
            if target and "properties" in schemas[target] and target != "ProvenanceOut":
                todo.append(target)
    return seen


@pytest.mark.parametrize("kind", ["fraction", "multiple", "slope"])
def test_every_unitless_field_states_its_kind(schemas, kind):
    names = _candidate_schemas(schemas)
    for field in _kind_table()[kind]:
        parent, _, leaf = field.replace("[]", "").rpartition(".")
        owners = [_child(schemas, "CandidateDetailOut", parent)] if parent else names
        found = [
            schemas[o]["properties"][leaf] for o in owners if leaf in schemas[o]["properties"]
        ]
        assert found, field
        for prop in found:
            assert f"Kind: {kind}" in prop.get("description", ""), field
