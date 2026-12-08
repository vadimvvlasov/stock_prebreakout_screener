"""Run, candidate and trade reads and result publishing (ADR-035).

Every SQL value is a bound parameter. Sort columns come from fixed maps keyed by
the service enums; the only text pasted into SQL is from those maps.

Keyset order: ``<column> <dir> NULLS LAST, <id> ASC``. After a position
``(v, id)`` the next rows are, for a non-null ``v``: ``col <op> v``, or
``col = v AND id > id``, or ``col IS NULL``; for a null ``v``: ``col IS NULL
AND id > id`` (``<op>`` is ``>`` ascending, ``<`` descending). Text compares
with ``COLLATE "C"`` so the order does not depend on the server locale.
"""

from collections.abc import Sequence
from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb

from screener.db.connection import ConnectionSource
from screener.jobs.clock import Clock
from screener.jobs.params import decode_request
from screener.services.errors import InvalidCursorError
from screener.services.models import JobStatus, Provenance, RunType
from screener.services.ports import RowPosition, RunOfJob, RunPosition
from screener.services.queries import (
    CandidateQuery,
    CandidateSort,
    RunListQuery,
    SortOrder,
    TradeQuery,
    TradeSort,
)
from screener.services.results import (
    BacktestSummary,
    Candidate,
    CandidateDetail,
    RunRecord,
    ScreenerSummary,
    StoredTrade,
    Summary,
    Trade,
)
from screener.storage.codec import from_json, to_json
from screener.storage.common import (
    fetch_all,
    fetch_one,
    parse_uuid,
    unavailable_on_connection_loss,
    utc,
)

_CANDIDATE_COLUMN = {
    CandidateSort.SCORE: "score",
    CandidateSort.TICKER: 'ticker COLLATE "C"',
    CandidateSort.DISTANCE_TO_RESISTANCE: "distance_to_resistance",
    CandidateSort.BASE_WEEKS: "base_weeks",
    CandidateSort.BASE_DEPTH: "base_depth",
    CandidateSort.POSITION: "position",
    CandidateSort.DOLLAR_VOLUME_20D: "dollar_volume_20d",
}
_TRADE_COLUMN = {
    TradeSort.SIGNAL_DATE: "signal_date",
    TradeSort.TICKER: 'ticker COLLATE "C"',
    TradeSort.R_MULTIPLE: "net_r",
    TradeSort.ENTRY_DATE: "entry_date",
    TradeSort.EXIT_DATE: "exit_date",
}
_DIRECTION = {SortOrder.ASC: ("ASC", ">"), SortOrder.DESC: ("DESC", "<")}
_SUMMARY: dict[RunType, type] = {
    RunType.SCREENER: ScreenerSummary,
    RunType.BACKTEST: BacktestSummary,
}
_RUN_SELECT = """
    SELECT r.id, r.type, r.job_id, r.created_at, r.request, r.provenance, r.summary,
           j.status
    FROM runs r JOIN jobs j ON j.id = r.job_id
"""


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _keyset(
    column: str, id_column: str, order: SortOrder, after: RowPosition | None
) -> tuple[str, str, dict[str, Any]]:
    """(WHERE fragment, ORDER BY clause, params) for one keyset page."""
    direction, op = _DIRECTION[order]
    order_by = f"{column} {direction} NULLS LAST, {id_column} ASC"
    if after is None:
        return "TRUE", order_by, {}
    params = {"after_value": after.value, "after_id": after.row_id}
    if after.value is None:
        where = f"({column} IS NULL AND {id_column} > %(after_id)s)"
    else:
        where = (
            f"({column} {op} %(after_value)s"
            f" OR ({column} = %(after_value)s AND {id_column} > %(after_id)s)"
            f" OR {column} IS NULL)"
        )
    return where, order_by, params


def _run(row: dict) -> RunRecord:
    run_type, status = RunType(row["type"]), JobStatus(row["status"])
    summary: Summary | None = None
    if status is JobStatus.SUCCEEDED and row["summary"] is not None:
        summary = from_json(_SUMMARY[run_type], row["summary"])
    return RunRecord(
        run_id=str(row["id"]),
        run_type=run_type,
        job_id=str(row["job_id"]),
        status=status,
        created_at=utc(row["created_at"]),
        request=decode_request(run_type, row["request"]),
        provenance=from_json(Provenance, row["provenance"]),
        summary=summary,
    )


def _candidate(row: dict) -> Candidate:
    return Candidate(row["candidate_id"], from_json(CandidateDetail, row["detail"]))


def _trade(row: dict) -> StoredTrade:
    return StoredTrade(row["trade_id"], from_json(Trade, row["record"]))


class PostgresRunStore:
    """``RunStore`` and ``ResultStore`` over the 0002 tables."""

    def __init__(self, source: ConnectionSource, clock: Clock) -> None:
        self._source = source
        self._clock = clock

    # -- runs -----------------------------------------------------------------

    def get_run(self, run_type: RunType, run_id: str) -> RunRecord | None:
        key = parse_uuid(run_id)
        if key is None:
            return None
        with unavailable_on_connection_loss(), self._source() as conn:
            row = fetch_one(
                conn, _RUN_SELECT + " WHERE r.id = %s AND r.type = %s", (key, run_type.value)
            )
        return None if row is None else _run(row)

    def list_runs(
        self,
        run_type: RunType,
        query: RunListQuery,
        after: RunPosition | None,
        limit: int,
    ) -> Sequence[RunRecord]:
        where = ["r.type = %(type)s"]
        params: dict[str, Any] = {"type": run_type.value, "limit": limit}
        if query.status is not None:
            where.append("j.status = %(status)s")
            params["status"] = query.status.value
        if after is not None:
            after_id = parse_uuid(after.run_id)
            if after_id is None:
                raise InvalidCursorError
            where.append(
                "(r.created_at < %(after_at)s"
                " OR (r.created_at = %(after_at)s AND r.id > %(after_id)s))"
            )
            params |= {"after_at": after.created_at, "after_id": after_id}
        sql = (
            _RUN_SELECT
            + " WHERE " + " AND ".join(where)
            + " ORDER BY r.created_at DESC, r.id ASC LIMIT %(limit)s"
        )
        with unavailable_on_connection_loss(), self._source() as conn:
            return [_run(row) for row in fetch_all(conn, sql, params)]

    # -- candidates -------------------------------------------------------------

    def list_candidates(
        self,
        run_id: str,
        query: CandidateQuery,
        after: RowPosition | None,
        limit: int,
    ) -> Sequence[Candidate]:
        where = ["run_id = %(run)s", "state = ANY(%(states)s)"]
        params: dict[str, Any] = {
            "run": parse_uuid(run_id),
            "states": sorted(s.value for s in query.states),
            "limit": limit,
        }
        if query.q is not None:
            where.append(
                "(ticker ILIKE %(prefix)s ESCAPE '\\' OR name ILIKE %(prefix)s ESCAPE '\\')"
            )
            params["prefix"] = _escape_like(query.q) + "%"
        if query.sector is not None:
            where.append("sector_key = %(sector)s")
            params["sector"] = query.sector
        if query.min_score is not None:
            where.append("score >= %(min_score)s")
            params["min_score"] = query.min_score
        keyset, order_by, keyset_params = _keyset(
            _CANDIDATE_COLUMN[query.sort_by],
            'instrument_id COLLATE "C"',
            query.sort_order,
            after,
        )
        sql = (
            "SELECT candidate_id, detail FROM screener_candidates WHERE "
            + " AND ".join([*where, keyset])
            + f" ORDER BY {order_by} LIMIT %(limit)s"
        )
        with unavailable_on_connection_loss(), self._source() as conn:
            rows = fetch_all(conn, sql, params | keyset_params)
        return [_candidate(row) for row in rows]

    def get_candidate(self, run_id: str, candidate_id: str) -> Candidate | None:
        with unavailable_on_connection_loss(), self._source() as conn:
            row = fetch_one(
                conn,
                """SELECT candidate_id, detail FROM screener_candidates
                   WHERE run_id = %s AND candidate_id = %s""",
                (parse_uuid(run_id), candidate_id),
            )
        return None if row is None else _candidate(row)

    # -- trades -----------------------------------------------------------------

    def list_trades(
        self,
        run_id: str,
        query: TradeQuery,
        after: RowPosition | None,
        limit: int,
    ) -> Sequence[StoredTrade]:
        keyset, order_by, keyset_params = _keyset(
            _TRADE_COLUMN[query.sort_by], 'trade_id COLLATE "C"', query.sort_order, after
        )
        sql = (
            "SELECT trade_id, record FROM backtest_trades WHERE run_id = %(run)s AND "
            + keyset
            + f" ORDER BY {order_by} LIMIT %(limit)s"
        )
        params = {"run": parse_uuid(run_id), "limit": limit} | keyset_params
        with unavailable_on_connection_loss(), self._source() as conn:
            return [_trade(row) for row in fetch_all(conn, sql, params)]

    def get_trade(self, run_id: str, trade_id: str) -> StoredTrade | None:
        with unavailable_on_connection_loss(), self._source() as conn:
            row = fetch_one(
                conn,
                "SELECT trade_id, record FROM backtest_trades WHERE run_id = %s AND trade_id = %s",
                (parse_uuid(run_id), trade_id),
            )
        return None if row is None else _trade(row)

    # -- publishing ---------------------------------------------------------------

    def run_for_job(self, job_id: str) -> RunOfJob | None:
        key = parse_uuid(job_id)
        if key is None:
            return None
        with unavailable_on_connection_loss(), self._source() as conn:
            row = fetch_one(conn, "SELECT id, type FROM runs WHERE job_id = %s", (key,))
        return None if row is None else RunOfJob(str(row["id"]), RunType(row["type"]))

    def replace_screener_result(
        self,
        run_id: str,
        summary: ScreenerSummary,
        candidates: Sequence[tuple[Candidate, str | None]],
    ) -> None:
        rows = [
            (
                run_id, c.candidate_id, d.item.instrument_id, d.item.ticker, d.item.name,
                sector, d.item.state.value, d.item.score_total,
                d.item.distance_to_resistance, d.item.base_weeks, d.item.base_depth,
                d.item.position, d.item.dollar_volume_20d, Jsonb(to_json(d)),
            )
            for c, sector in candidates
            for d in (c.detail,)
        ]
        with unavailable_on_connection_loss(), self._source() as conn:
            conn.execute("DELETE FROM screener_candidates WHERE run_id = %s", (run_id,))
            conn.cursor().executemany(
                """INSERT INTO screener_candidates (run_id, candidate_id, instrument_id,
                       ticker, name, sector_key, state, score, distance_to_resistance,
                       base_weeks, base_depth, position, dollar_volume_20d, detail)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                rows,
            )
            self._set_summary(conn, run_id, to_json(summary))

    def replace_backtest_result(
        self, run_id: str, summary: BacktestSummary, trades: Sequence[StoredTrade]
    ) -> None:
        rows = [
            (
                run_id, s.trade_id, s.trade.ticker, s.trade.signal_date, s.trade.entry_date,
                s.trade.exit_date, s.trade.net_r, Jsonb(to_json(s.trade)),
            )
            for s in trades
        ]
        with unavailable_on_connection_loss(), self._source() as conn:
            conn.execute("DELETE FROM backtest_trades WHERE run_id = %s", (run_id,))
            conn.cursor().executemany(
                """INSERT INTO backtest_trades (run_id, trade_id, ticker, signal_date,
                       entry_date, exit_date, net_r, record)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                rows,
            )
            self._set_summary(conn, run_id, to_json(summary))

    def _set_summary(self, conn: Connection, run_id: str, summary: dict) -> None:
        conn.execute(
            "UPDATE runs SET summary = %s, published_at = %s WHERE id = %s",
            (Jsonb(summary), self._clock.now(), run_id),
        )
