from datetime import date

import pytest

from screener.services.errors import InvalidResultError, RunNotFoundError
from screener.services.models import RunType
from screener.services.ports import RunOfJob
from screener.services.publishing import ResultPublisher, scoped_id, sector_key
from screener.services.results import (
    MandatoryCheckId,
    ResultState,
    SectorFacet,
    StateCounts,
)
from tests.support.runs import METRICS, candidate, trade


class RecordingResultStore:
    def __init__(self, runs: dict[str, RunOfJob]) -> None:
        self._runs = runs
        self.published: list[tuple] = []

    def run_for_job(self, job_id):
        return self._runs.get(job_id)

    def replace_screener_result(self, run_id, summary, candidates):
        self.published.append((run_id, summary, list(candidates)))

    def replace_backtest_result(self, run_id, summary, trades):
        self.published.append((run_id, summary, list(trades)))


def _publisher():
    store = RecordingResultStore(
        {"js": RunOfJob("run-s", RunType.SCREENER), "jb": RunOfJob("run-b", RunType.BACKTEST)}
    )
    return ResultPublisher(store), store


@pytest.mark.parametrize(
    ("label", "key"),
    [("Information Technology", "information_technology"), ("  Health-Care ", "health_care"),
     ("Real Estate & REITs", "real_estate_reits")],
)
def test_sector_key(label, key):
    assert sector_key(label) == key


def test_sector_key_of_symbols_only_is_invalid():
    with pytest.raises(InvalidResultError):
        sector_key("&&")


def test_screener_summary_counts_states_and_candidate_facets():
    publisher, store = _publisher()
    details = [
        candidate("A"),
        candidate("B", state=ResultState.BREAKOUT_WATCH, sector="Energy"),
        candidate("C", failed=[MandatoryCheckId.RESISTANCE], sector="Energy"),
        candidate("D", sector=None),
    ]
    ref = publisher.publish_screener("js", details, synthetic=True)
    assert (ref.run_id, ref.synthetic) == ("run-s", True)
    run_id, summary, rows = store.published[0]
    assert run_id == "run-s"
    assert summary.counts_by_state == StateCounts(2, 1, 0, 1)
    assert summary.evaluated == 4
    # Energy: B is a candidate, C is not_candidate; D has no sector.
    assert summary.sectors == (
        SectorFacet("energy", "Energy", 1),
        SectorFacet("information_technology", "Information Technology", 1),
    )
    assert [(c.candidate_id, key) for c, key in rows][3] == (scoped_id("run-s", "D"), None)


def test_candidate_ids_are_deterministic_and_run_scoped():
    assert scoped_id("r1", "AAA") == scoped_id("r1", "AAA") != scoped_id("r2", "AAA")


def test_duplicate_instrument_is_invalid():
    publisher, store = _publisher()
    with pytest.raises(InvalidResultError):
        publisher.publish_screener("js", [candidate("A"), candidate("A")], synthetic=True)
    assert store.published == []


def test_two_labels_with_one_key_are_invalid():
    publisher, _ = _publisher()
    with pytest.raises(InvalidResultError):
        publisher.publish_screener(
            "js", [candidate("A", sector="Health Care"), candidate("B", sector="Health-Care")],
            synthetic=True,
        )


def test_unknown_job_or_wrong_run_type_is_refused():
    publisher, _ = _publisher()
    with pytest.raises(RunNotFoundError):
        publisher.publish_screener("missing", [], synthetic=True)
    with pytest.raises(InvalidResultError):
        publisher.publish_backtest("js", [], METRICS, synthetic=True)


def test_empty_screener_result_has_zero_counts_not_null():
    publisher, store = _publisher()
    publisher.publish_screener("js", [], synthetic=False)
    summary = store.published[0][1]
    assert (summary.counts_by_state, summary.evaluated, summary.sectors) == (
        StateCounts(0, 0, 0, 0), 0, (),
    )


def test_duplicate_trade_signal_is_invalid():
    publisher, _ = _publisher()
    rows = [trade("A", date(2025, 1, 6)), trade("A", date(2025, 1, 6))]
    with pytest.raises(InvalidResultError):
        publisher.publish_backtest("jb", rows, METRICS, synthetic=True)
