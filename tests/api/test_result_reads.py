"""Run lists, candidates and trades: filters, sort, cursor paging, detail.
Real PostgreSQL, synthetic results published by the real worker runner."""

import base64
import json
from datetime import date, timedelta

import pytest

from screener.services.results import (
    MandatoryCheckId,
    ResultState,
    SimulationStatus,
    TradeEntryStatus,
    TradeOutcome,
)
from tests.support.runs import (
    BACKTEST_BODY,
    SCREENER_BODY,
    candidate,
    harness,
    trade,
)

SCREENER, BACKTEST = "/api/v1/screener-runs", "/api/v1/backtest-runs"
NOT_CANDIDATE = [MandatoryCheckId.RISING_LOWS]
CANDIDATES = [
    candidate("AAA", score=80.0, distance=0.01, base_weeks=20),
    candidate("BBB", score=80.0, distance=None, base_weeks=None, name="Bravo"),
    candidate("CCC", score=None, distance=0.03, state=ResultState.BREAKOUT_WATCH,
              sector="Health Care"),
    candidate("DDD", score=40.0, distance=-0.02, state=ResultState.CONFIRMED_BREAKOUT,
              sector="Financials"),
    candidate("EEE", score=30.0, failed=NOT_CANDIDATE),
    candidate("AB", score=55.0, name="Alpha Beta", sector=None),
    candidate("A_B", score=None, name="Under_score Inc"),
]
SORTS = ["score", "ticker", "distance_to_resistance", "base_weeks", "base_depth", "position",
         "dollar_volume_20d"]
ALL_STATES = "state=pre_breakout&state=breakout_watch&state=confirmed_breakout&state=not_candidate"


@pytest.fixture
def screener_run(db, clock):
    h = harness(db, clock, candidates=CANDIDATES)
    run_id = h.client.post(SCREENER, json=SCREENER_BODY).json()["run_id"]
    h.run_next()
    return h, run_id


def _tickers(h, url) -> list[str]:
    response = h.client.get(url)
    assert response.status_code == 200, response.text
    return [item["ticker"] for item in response.json()["items"]]


def _walk(h, url, limit=1) -> list[dict]:
    """Every page with ``limit``; asserts the last page closes the walk."""
    items, cursor = [], None
    sep = "&" if "?" in url else "?"
    for _ in range(100):
        page_url = f"{url}{sep}limit={limit}" + (f"&cursor={cursor}" if cursor else "")
        body = h.client.get(page_url).json()
        items += body["items"]
        cursor = body["page"]["next_cursor"]
        assert body["page"]["has_more"] is (cursor is not None)
        if cursor is None:
            return items
    raise AssertionError("pagination did not end")


# -- candidates: defaults and filters ------------------------------------------------


def test_default_list_is_pre_breakout_and_watch_by_score_desc_nulls_last(screener_run):
    h, run_id = screener_run
    # 80 AAA / 80 BBB (tie -> instrument_id asc), 55 AB, then null scores A_B, CCC.
    assert _tickers(h, f"{SCREENER}/{run_id}/candidates") == ["AAA", "BBB", "AB", "A_B", "CCC"]


def test_not_candidate_only_when_asked(screener_run):
    h, run_id = screener_run
    assert _tickers(h, f"{SCREENER}/{run_id}/candidates?state=not_candidate") == ["EEE"]
    assert len(_tickers(h, f"{SCREENER}/{run_id}/candidates?{ALL_STATES}")) == 7


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("aaa", ["AAA"]),
        ("a", ["AAA", "AB", "A_B"]),
        ("alpha", ["AB"]),
        ("bra", ["BBB"]),
        ("A_", ["A_B"]),
        ("%", []),
        ("\\", []),
        ("under_", ["A_B"]),
    ],
)
def test_q_is_case_insensitive_prefix_with_literal_wildcards(screener_run, q, expected):
    h, run_id = screener_run
    from urllib.parse import quote

    url = f"{SCREENER}/{run_id}/candidates?{ALL_STATES}&sort_by=ticker&sort_order=asc&q={quote(q)}"
    assert _tickers(h, url) == expected


def test_sector_filter_uses_facet_key(screener_run):
    h, run_id = screener_run
    url = f"{SCREENER}/{run_id}/candidates?{ALL_STATES}&sector=health_care"
    assert _tickers(h, url) == ["CCC"]


def test_unknown_sector_is_422(screener_run):
    h, run_id = screener_run
    response = h.client.get(f"{SCREENER}/{run_id}/candidates?sector=energy")
    assert (response.status_code, response.json()["code"]) == (422, "VALIDATION_ERROR")


@pytest.mark.parametrize(("min_score", "expected"), [(80, ["AAA", "BBB"]), (80.01, []),
                                                     (79.99, ["AAA", "BBB"]), (0, ["AAA", "BBB", "AB"])])
def test_min_score_is_inclusive_and_null_never_matches(screener_run, min_score, expected):
    h, run_id = screener_run
    assert _tickers(h, f"{SCREENER}/{run_id}/candidates?min_score={min_score}") == expected


# -- candidates: sort and paging -------------------------------------------------------


@pytest.mark.parametrize("order", ["asc", "desc"])
@pytest.mark.parametrize("sort_by", SORTS)
def test_paging_with_limit_1_matches_one_large_page(screener_run, sort_by, order):
    h, run_id = screener_run
    url = f"{SCREENER}/{run_id}/candidates?{ALL_STATES}&sort_by={sort_by}&sort_order={order}"
    whole = h.client.get(url + "&limit=100").json()
    assert whole["page"] == {"limit": 100, "next_cursor": None, "has_more": False}
    walked = _walk(h, url)
    assert [i["candidate_id"] for i in walked] == [i["candidate_id"] for i in whole["items"]]
    assert len({i["candidate_id"] for i in walked}) == 7


@pytest.mark.parametrize(("order", "expected"), [
    ("asc", ["DDD", "AAA", "CCC", "AB", "A_B", "EEE", "BBB"]),
    ("desc", ["AB", "A_B", "EEE", "CCC", "AAA", "DDD", "BBB"]),
])
def test_null_sort_values_come_last_in_both_orders(screener_run, order, expected):
    h, run_id = screener_run
    # distance: DDD -0.02, AAA 0.01, CCC 0.03, AB/A_B/EEE 0.05 (tie -> instrument_id), BBB null.
    url = f"{SCREENER}/{run_id}/candidates?{ALL_STATES}&sort_by=distance_to_resistance&sort_order={order}"
    assert [i["ticker"] for i in _walk(h, url, limit=2)] == expected


# -- candidates: cursor binding --------------------------------------------------------


def _first_cursor(h, url) -> str:
    return h.client.get(url + "&limit=1").json()["page"]["next_cursor"]


@pytest.mark.parametrize(
    "other",
    [
        "?sort_by=ticker",
        "?sort_order=asc",
        "?state=pre_breakout",
        "?q=a",
        "?min_score=1",
        "?sector=information_technology",
    ],
)
def test_cursor_from_another_query_is_400(screener_run, other):
    h, run_id = screener_run
    base = f"{SCREENER}/{run_id}/candidates"
    cursor = _first_cursor(h, base + "?state=pre_breakout&state=breakout_watch")
    response = h.client.get(f"{base}{other}&cursor={cursor}")
    assert (response.status_code, response.json()["code"]) == (400, "INVALID_CURSOR")


def test_cursor_from_another_run_is_400(db, clock):
    h = harness(db, clock, candidates=CANDIDATES)
    a = h.client.post(SCREENER, json=SCREENER_BODY).json()["run_id"]
    b = h.client.post(SCREENER, json=SCREENER_BODY).json()["run_id"]
    h.run_next()
    h.run_next()
    cursor = _first_cursor(h, f"{SCREENER}/{a}/candidates?sort_by=score")
    response = h.client.get(f"{SCREENER}/{b}/candidates?sort_by=score&cursor={cursor}")
    assert (response.status_code, response.json()["code"]) == (400, "INVALID_CURSOR")


def _tamper(cursor: str) -> list[str]:
    body, _, checksum = cursor.partition(".")
    data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    data["k"][0] = "ZZZ"  # move the position, keep the old checksum
    raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    edited = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return [cursor[:-3], cursor[:10], f"{edited}.{checksum}", "not-a-cursor", body]


def test_tampered_or_truncated_cursor_is_400(screener_run):
    h, run_id = screener_run
    url = f"{SCREENER}/{run_id}/candidates?sort_by=ticker"
    cursor = _first_cursor(h, url)
    for bad in _tamper(cursor):
        response = h.client.get(f"{url}&cursor={bad}")
        assert (response.status_code, response.json()["code"]) == (400, "INVALID_CURSOR"), bad


def test_cursor_holds_no_sql_or_column_name(screener_run):
    h, run_id = screener_run
    cursor = _first_cursor(h, f"{SCREENER}/{run_id}/candidates?sort_by=dollar_volume_20d")
    raw = base64.urlsafe_b64decode(cursor.partition(".")[0] + "==").decode()
    for word in ("dollar_volume_20d", "SELECT", "ORDER", "score", "instrument_id"):
        assert word not in raw


# -- candidate detail --------------------------------------------------------------------


def test_candidate_detail_has_list_fields_evidence_and_provenance(screener_run):
    h, run_id = screener_run
    item = h.client.get(f"{SCREENER}/{run_id}/candidates?q=EEE&state=not_candidate").json()["items"][0]
    assert item["instrument_id"] == item["ticker"] == "EEE"
    assert (item["mandatory_passed"], item["failed_check_ids"]) == (False, ["rising_lows"])
    detail = h.client.get(f"{SCREENER}/{run_id}/candidates/{item['candidate_id']}").json()
    assert {k: detail[k] for k in item} == item
    assert [c["id"] for c in detail["checks"]] == [c.value for c in MandatoryCheckId]
    assert [r["role"] for r in detail["relative_strength"]] == ["spy", "sector", "industry"]
    assert detail["base"] is None
    assert detail["provenance"]["snapshot_id"] == SCREENER_BODY["snapshot_id"]


def test_candidate_of_run_a_requested_under_run_b_is_404(db, clock):
    h = harness(db, clock, candidates=CANDIDATES)
    a = h.client.post(SCREENER, json=SCREENER_BODY).json()["run_id"]
    b = h.client.post(SCREENER, json=SCREENER_BODY).json()["run_id"]
    h.run_next()
    h.run_next()
    candidate_id = h.client.get(f"{SCREENER}/{a}/candidates").json()["items"][0]["candidate_id"]
    assert h.client.get(f"{SCREENER}/{a}/candidates/{candidate_id}").status_code == 200
    response = h.client.get(f"{SCREENER}/{b}/candidates/{candidate_id}")
    assert (response.status_code, response.json()["code"]) == (404, "RESOURCE_NOT_FOUND")


@pytest.mark.parametrize("run_id", ["not-a-uuid", "00000000-0000-0000-0000-000000000000"])
def test_unknown_run_is_404_everywhere(db, clock, run_id):
    h = harness(db, clock)
    for url in (f"{SCREENER}/{run_id}", f"{SCREENER}/{run_id}/candidates",
                f"{SCREENER}/{run_id}/candidates/x", f"{BACKTEST}/{run_id}",
                f"{BACKTEST}/{run_id}/trades", f"{BACKTEST}/{run_id}/trades/x"):
        response = h.client.get(url)
        assert (response.status_code, response.json()["code"]) == (404, "RESOURCE_NOT_FOUND"), url


def test_screener_run_is_not_found_as_backtest_run(screener_run):
    h, run_id = screener_run
    assert h.client.get(f"{BACKTEST}/{run_id}").status_code == 404


def test_run_summary_has_counts_evaluated_and_sector_facets(screener_run):
    h, run_id = screener_run
    run = h.client.get(f"{SCREENER}/{run_id}").json()
    # 7 rows: 4 pre_breakout (AAA, BBB, AB, A_B), 1 watch, 1 confirmed, 1 not_candidate.
    assert run["counts_by_state"] == {
        "pre_breakout": 4, "breakout_watch": 1, "confirmed_breakout": 1, "not_candidate": 1,
    }
    assert run["evaluated"] == 7
    # IT: AAA, BBB, A_B candidates (EEE is not_candidate); AB has no sector.
    assert run["facets"] == {"sectors": [
        {"key": "financials", "label": "Financials", "count": 1},
        {"key": "health_care", "label": "Health Care", "count": 1},
        {"key": "information_technology", "label": "Information Technology", "count": 3},
    ]}


# -- run lists -----------------------------------------------------------------------------


def test_run_list_newest_first_with_status_filter_and_latest_succeeded(db, clock):
    h = harness(db, clock, candidates=CANDIDATES)
    ids = []
    for _ in range(3):
        ids.append(h.client.post(SCREENER, json=SCREENER_BODY).json()["run_id"])
        clock.advance(timedelta(seconds=1))
    h.run_next()  # the oldest job is claimed first and succeeds
    listed = [r["run_id"] for r in h.client.get(SCREENER).json()["items"]]
    assert listed == ids[::-1]
    latest = h.client.get(f"{SCREENER}?status=succeeded&limit=1").json()
    assert [r["run_id"] for r in latest["items"]] == [ids[0]]
    assert latest["items"][0]["evaluated"] == 7
    queued = h.client.get(f"{SCREENER}?status=queued").json()["items"]
    assert [r["run_id"] for r in queued] == ids[:0:-1]
    assert h.client.get(BACKTEST).json()["items"] == []


def test_run_list_paging_breaks_created_at_ties_by_run_id(db, clock):
    h = harness(db, clock)
    ids = {h.client.post(SCREENER, json=SCREENER_BODY).json()["run_id"] for _ in range(4)}
    walked = [r["run_id"] for r in _walk(h, SCREENER)]
    assert walked == sorted(ids)
    cursor = h.client.get(f"{SCREENER}?limit=1").json()["page"]["next_cursor"]
    response = h.client.get(f"{SCREENER}?status=queued&cursor={cursor}")
    assert (response.status_code, response.json()["code"]) == (400, "INVALID_CURSOR")


# -- trades --------------------------------------------------------------------------------

D = date(2025, 3, 3)
TRADES = [
    trade("ZZZ", D, net_r=2.0),
    trade("AAA", D, net_r=-1.0, outcome=TradeOutcome.STOP),
    trade("AAA", D + timedelta(days=7), net_r=None, status=SimulationStatus.OPEN),
    trade("MMM", D - timedelta(days=7), net_r=0.5, outcome=TradeOutcome.TIME_EXIT),
    trade("PPP", D, status=None, entry_status=TradeEntryStatus.PENDING),
    trade("GGG", D, status=SimulationStatus.NOT_ENTERED, entry_status=TradeEntryStatus.GAP_THROUGH_STOP),
]
TRADE_SORTS = ["signal_date", "ticker", "r_multiple", "entry_date", "exit_date"]


@pytest.fixture
def backtest_run(db, clock):
    h = harness(db, clock, trades=TRADES)
    run_id = h.client.post(BACKTEST, json=BACKTEST_BODY).json()["run_id"]
    h.run_next()
    return h, run_id


def test_backtest_summary_counts_and_metrics(backtest_run):
    h, run_id = backtest_run
    run = h.client.get(f"{BACKTEST}/{run_id}").json()
    assert run["status"] == "succeeded"
    assert run["trade_count"] == 6
    # Closed: ZZZ target, AAA stop, MMM time_exit; AAA open; PPP pending; GGG not entered.
    assert run["counts"] == {"executed": 3, "open": 1, "unresolved": 0, "pending": 1, "not_entered": 1}
    assert run["outcome_counts"] == {"target": 1, "stop": 1, "time_exit": 1}
    assert run["metrics"]["target_rate"] == 0.5
    assert (run["start_date"], run["end_date"]) == ("2025-01-01", "2025-12-31")
    assert run["execution_model_version_id"] == BACKTEST_BODY["execution_model_version_id"]


def test_trades_default_sort_is_signal_date_asc_then_trade_id(backtest_run):
    h, run_id = backtest_run
    items = h.client.get(f"{BACKTEST}/{run_id}/trades").json()["items"]
    dates = [i["signal_date"] for i in items]
    assert dates == sorted(dates)
    same_day = [i["trade_id"] for i in items if i["signal_date"] == D.isoformat()]
    assert same_day == sorted(same_day)


@pytest.mark.parametrize("order", ["asc", "desc"])
@pytest.mark.parametrize("sort_by", TRADE_SORTS)
def test_trade_paging_with_limit_1_matches_one_large_page(backtest_run, sort_by, order):
    h, run_id = backtest_run
    url = f"{BACKTEST}/{run_id}/trades?sort_by={sort_by}&sort_order={order}"
    whole = [i["trade_id"] for i in h.client.get(url + "&limit=100").json()["items"]]
    assert [i["trade_id"] for i in _walk(h, url)] == whole
    assert len(set(whole)) == 6


def test_r_multiple_sort_puts_nulls_last(backtest_run):
    h, run_id = backtest_run
    items = _walk(h, f"{BACKTEST}/{run_id}/trades?sort_by=r_multiple&sort_order=desc", limit=2)
    assert [i["net_r"] for i in items][:3] == [2.0, 0.5, -1.0]
    assert [i["net_r"] for i in items][3:] == [None, None, None]


def test_trade_detail_has_all_columns_and_provenance(backtest_run):
    h, run_id = backtest_run
    url = f"{BACKTEST}/{run_id}/trades?sort_by=r_multiple&sort_order=desc&limit=1"
    item = h.client.get(url).json()["items"][0]
    detail = h.client.get(f"{BACKTEST}/{run_id}/trades/{item['trade_id']}").json()
    assert {k: detail[k] for k in item} == item
    assert (detail["ticker"], detail["outcome"], detail["net_r"]) == ("ZZZ", "target", 2.0)
    assert (detail["entry_fill"], detail["commission"], detail["risk"]) == (101.1, 0.1, 6.0)
    assert detail["provenance"]["execution_model_version_id"] == BACKTEST_BODY["execution_model_version_id"]


def test_trade_of_another_run_is_404(db, clock):
    h = harness(db, clock, trades=TRADES)
    a = h.client.post(BACKTEST, json=BACKTEST_BODY).json()["run_id"]
    b = h.client.post(BACKTEST, json=BACKTEST_BODY).json()["run_id"]
    h.run_next()
    h.run_next()
    trade_id = h.client.get(f"{BACKTEST}/{a}/trades").json()["items"][0]["trade_id"]
    response = h.client.get(f"{BACKTEST}/{b}/trades/{trade_id}")
    assert (response.status_code, response.json()["code"]) == (404, "RESOURCE_NOT_FOUND")


def test_republishing_replaces_rows_instead_of_adding(backtest_run):
    """At-least-once: a second publish for the same job keeps one copy."""
    h, run_id = backtest_run
    job_id = h.client.get(f"{BACKTEST}/{run_id}").json()["job_id"]
    from tests.support.runs import METRICS

    h.publisher.publish_backtest(job_id, TRADES[:2], METRICS, synthetic=True)
    assert len(h.client.get(f"{BACKTEST}/{run_id}/trades").json()["items"]) == 2
