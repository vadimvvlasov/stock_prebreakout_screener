"""Command line entrypoint: ``screener``.

Each command is registered by its own function listed in ``REGISTRARS``.
Adding a command or group means writing a registrar and appending it there;
existing registrars and ``main`` stay untouched.
"""

import argparse
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import screener
from screener.calendars import CalendarRangeError, NyseCalendar
from screener.calendars.protocol import TradingCalendar
from screener.data.batch_fetcher import RateLimitStreakError
from screener.data.corporate_actions import (
    ActionExtractor,
    CorporateActionsIngester,
    CorporateActionsStore,
    RawSnapshotReader,
)
from screener.data.fetch_history import (
    SymbolInputError,
    read_snapshot_symbols,
    read_symbols_file,
    run_fetch_history,
)
from screener.data.ingest_corporate_actions import (
    RawDirectoryError,
    ingest_directory,
)
from screener.data.quality_report import write as write_quality_report
from screener.data.quality_report_calendar import read_calendar_source
from screener.data.quality_report_job import (
    QualityReportInputs,
    QualityReportJob,
    QualityReportJobError,
)
from screener.data.snapshot_freeze import (
    BuildDirScanner,
    SnapshotError,
    SnapshotMetadata,
    SourceUrl,
    freeze,
)
from screener.data.snapshot_verify import SnapshotVerifyError, verify
from screener.data.yfinance_adapter import FetchFunction, yfinance_fetch
from screener.domain.enums import AdjustmentMode
from screener.execution.experiment_manifest import (
    GitInfoProvider,
    LocalFileStore,
    SubprocessGit,
)
from screener.execution.reproducibility_check import (
    ReproducibilityError,
    Rerun,
    check_reproducibility,
)
from screener.execution.screen_scan import (
    ScreenError,
    format_header,
    format_lines,
    screen_snapshot,
    write_screen,
)
from screener.execution.screen_wiring import ScreenServices, default_services
from screener.universe.nasdaq_trader import NasdaqTraderParseError
from screener.universe.nasdaq_trader_download import (
    DEFAULT_ROOT,
    Clock,
    HttpClient,
    NasdaqTraderDownloadError,
    UrllibHttpClient,
    download_nasdaq_trader,
)
from screener.universe.snapshot_job import (
    SnapshotJobError,
    format_diff_counts,
    run_universe_snapshot,
)

Handler = Callable[[argparse.Namespace], int]
Registrar = Callable[["argparse._SubParsersAction[argparse.ArgumentParser]"], None]

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130


def _register_version(subparsers) -> None:
    parser = subparsers.add_parser("version", help="print the screener version")
    parser.set_defaults(handler=_run_version)


def _run_version(args: argparse.Namespace) -> int:
    print(screener.__version__)
    return EXIT_OK


def _register_placeholder_group(subparsers, name: str, summary: str) -> None:
    """Register a command group with no subcommands yet."""
    parser = subparsers.add_parser(
        name,
        help=summary,
        description=f"{summary}. No commands exist yet.",
    )
    parser.set_defaults(handler=lambda args, p=parser: _print_help(p))


def _print_help(parser: argparse.ArgumentParser) -> int:
    parser.print_help()
    return EXIT_OK


def _register_data(subparsers) -> None:
    parser = subparsers.add_parser(
        "data",
        help="Data ingestion and snapshots",
        description="Data ingestion and snapshots.",
    )
    parser.set_defaults(handler=lambda args, p=parser: _print_help(p))
    commands = parser.add_subparsers(dest="data_command", metavar="<command>")
    for register in DATA_REGISTRARS:
        register(commands)


def _register_snapshot_verify(subparsers) -> None:
    parser = subparsers.add_parser(
        "snapshot-verify",
        help="verify the checksums of a frozen snapshot",
    )
    parser.add_argument("snapshot_dir", type=Path, help="frozen snapshot directory")
    parser.set_defaults(handler=_run_snapshot_verify)


def _run_snapshot_verify(args: argparse.Namespace) -> int:
    try:
        result = verify(args.snapshot_dir)
    except SnapshotVerifyError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    for kind, paths in (
        ("missing", result.missing),
        ("extra", result.extra),
        ("modified", result.modified),
    ):
        for path in paths:
            print(f"{kind}: {path}")
    if not result.snapshot_hash_matches:
        print(
            "snapshot_hash mismatch: "
            f"stored {result.stored_snapshot_hash} "
            f"recomputed {result.computed_snapshot_hash}"
        )
    if result.ok:
        print(f"ok: {args.snapshot_dir}")
        return EXIT_OK
    print(f"failed: {args.snapshot_dir}")
    return EXIT_FAILED


def make_screen_run_registrar(services_factory: Callable[[], ScreenServices]):
    """Registrar of ``screen run``; the services (lookups, engine) are injected."""

    def register(subparsers) -> None:
        parser = subparsers.add_parser(
            "run",
            help="screen the latest completed session of a frozen snapshot",
        )
        parser.add_argument("--snapshot", required=True, help="snapshot id")
        parser.add_argument(
            "--snapshots-root",
            type=Path,
            default=Path("data/snapshots"),
            help="snapshots directory (default: data/snapshots)",
        )
        parser.add_argument(
            "--output-dir",
            type=Path,
            help="output directory (default: data/screens/<snapshot_id>)",
        )
        parser.set_defaults(
            handler=lambda args: _run_screen_run(args, services_factory)
        )

    return register


def _run_screen_run(
    args: argparse.Namespace, services_factory: Callable[[], ScreenServices]
) -> int:
    snapshot_id: str = args.snapshot
    if Path(snapshot_id).name != snapshot_id or snapshot_id in ("", ".", ".."):
        print(f"error: invalid snapshot id {snapshot_id!r}", file=sys.stderr)
        return EXIT_FAILED
    output_dir = args.output_dir or Path("data/screens") / snapshot_id
    try:
        result = screen_snapshot(args.snapshots_root / snapshot_id, services_factory())
        write_screen(result, output_dir)
    except ScreenError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(format_header(result))
    for line in format_lines(result):
        print(line)
    return EXIT_OK


def make_screen_registrar(registrars: Sequence[Registrar]) -> Registrar:
    def register(subparsers) -> None:
        parser = subparsers.add_parser(
            "screen",
            help="Run the screener",
            description="Run the screener.",
        )
        parser.set_defaults(handler=lambda args, p=parser: _print_help(p))
        commands = parser.add_subparsers(dest="screen_command", metavar="<command>")
        for register_command in registrars:
            register_command(commands)

    return register


SCREEN_REGISTRARS: list[Registrar] = [make_screen_run_registrar(default_services)]
_register_screen = make_screen_registrar(SCREEN_REGISTRARS)


def unwired_rerun(config, snapshot_dir, out_dir) -> None:
    """Default re-run until the real backtest is wired to the CLI (#247)."""
    raise NotImplementedError("the real backtest re-run is not wired yet (#247)")


def make_backtest_reproduce_registrar(
    rerun: Rerun, git_factory: Callable[[], GitInfoProvider]
) -> Registrar:
    """Registrar of ``backtest reproduce``; re-run function and git are injected."""

    def register(subparsers) -> None:
        parser = subparsers.add_parser(
            "reproduce",
            help="re-run a finished run from its manifest and compare output hashes",
        )
        parser.add_argument("run_dir", type=Path, help="finished run directory")
        parser.add_argument(
            "--out", type=Path, help="empty directory for the re-run (default: temp)"
        )
        parser.add_argument(
            "--snapshots-root",
            type=Path,
            default=Path("data/snapshots"),
            help="snapshots directory (default: data/snapshots)",
        )
        parser.add_argument(
            "--lock-path",
            type=Path,
            default=Path("uv.lock"),
            help="current uv.lock to compare (default: uv.lock)",
        )
        parser.set_defaults(
            handler=lambda args: _run_backtest_reproduce(args, rerun, git_factory)
        )

    return register


def _run_backtest_reproduce(
    args: argparse.Namespace,
    rerun: Rerun,
    git_factory: Callable[[], GitInfoProvider],
) -> int:
    try:
        report = check_reproducibility(
            args.run_dir,
            rerun,
            store=LocalFileStore(),
            git=git_factory(),
            snapshots_root=args.snapshots_root,
            lock_path=args.lock_path,
            out_dir=args.out,
        )
    except ReproducibilityError as error:
        print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
        return error.exit_code
    print(report.render_text())
    return report.exit_code


def make_backtest_registrar(registrars: Sequence[Registrar]) -> Registrar:
    def register(subparsers) -> None:
        parser = subparsers.add_parser(
            "backtest",
            help="Run backtests",
            description="Run backtests.",
        )
        parser.set_defaults(handler=lambda args, p=parser: _print_help(p))
        commands = parser.add_subparsers(dest="backtest_command", metavar="<command>")
        for register_command in registrars:
            register_command(commands)

    return register


BACKTEST_REGISTRARS: list[Registrar] = [
    make_backtest_reproduce_registrar(unwired_rerun, lambda: SubprocessGit(Path.cwd()))
]
_register_backtest = make_backtest_registrar(BACKTEST_REGISTRARS)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _register_universe_snapshot(subparsers) -> None:
    parser = subparsers.add_parser(
        "universe-snapshot",
        help="download, parse, classify and diff the Nasdaq Trader universe",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="data directory (default: data); raw files go to "
        "<data-dir>/raw/nasdaq_trader, parsed output to <data-dir>/universe",
    )
    parser.add_argument("--raw-root", type=Path, help="override the raw root")
    parser.add_argument("--parsed-root", type=Path, help="override the parsed root")
    parser.set_defaults(handler=_run_universe_snapshot)


def _run_universe_snapshot(args: argparse.Namespace) -> int:
    raw_root = args.raw_root or args.data_dir / "raw" / "nasdaq_trader"
    parsed_root = args.parsed_root or args.data_dir / "universe"
    try:
        result = run_universe_snapshot(
            UrllibHttpClient(), _utc_now, raw_root, parsed_root
        )
    except (NasdaqTraderDownloadError, NasdaqTraderParseError, SnapshotJobError) as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_FAILED
    print(f"snapshot {result.name}: {result.parsed_directory}")
    if result.diff_summary is None:
        print("no previous snapshot, no diff written")
    else:
        print(
            f"diff vs {result.previous_name}: {format_diff_counts(result.diff_summary)}"
        )
    return EXIT_OK


def make_download_nasdaq_trader_registrar(
    client_factory: Callable[[], HttpClient], clock: Clock
) -> Registrar:
    """Registrar of ``data download-nasdaq-trader``; client and clock are injected."""

    def register(subparsers) -> None:
        parser = subparsers.add_parser(
            "download-nasdaq-trader",
            help="download the raw Nasdaq Trader symbol files",
        )
        parser.add_argument(
            "--root",
            type=Path,
            default=DEFAULT_ROOT,
            help=f"output root (default: {DEFAULT_ROOT})",
        )
        parser.set_defaults(
            handler=lambda args: _run_download_nasdaq_trader(
                args, client_factory, clock
            )
        )

    return register


def _run_download_nasdaq_trader(
    args: argparse.Namespace,
    client_factory: Callable[[], HttpClient],
    clock: Clock,
) -> int:
    try:
        directory = download_nasdaq_trader(client_factory(), clock, args.root)
    except NasdaqTraderDownloadError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(directory)
    return EXIT_OK


def make_fetch_history_registrar(
    fetch: FetchFunction, sleep: Callable[[float], None], clock: Clock
) -> Registrar:
    """Registrar of ``data fetch-history``; fetch, sleep and clock are injected."""

    def register(subparsers) -> None:
        parser = subparsers.add_parser(
            "fetch-history",
            help="fetch daily yfinance history for many symbols (resumable)",
        )
        source = parser.add_mutually_exclusive_group(required=True)
        source.add_argument("--symbols-file", type=Path, help="one symbol per line")
        source.add_argument(
            "--universe-snapshot",
            type=Path,
            help="parsed universe snapshot directory; fetches decision include",
        )
        parser.add_argument(
            "--data-dir",
            type=Path,
            default=Path("data"),
            help="data directory (default: data); output in <data-dir>/raw/yfinance",
        )
        parser.add_argument("--root", type=Path, help="override the output root")
        parser.add_argument("--log-path", type=Path, help="override the fetch log")
        parser.set_defaults(
            handler=lambda args: _run_fetch_history(args, fetch, sleep, clock)
        )

    return register


def _run_fetch_history(
    args: argparse.Namespace,
    fetch: FetchFunction,
    sleep: Callable[[float], None],
    clock: Clock,
) -> int:
    try:
        if args.symbols_file is not None:
            symbols = read_symbols_file(args.symbols_file)
        else:
            symbols = read_snapshot_symbols(args.universe_snapshot)
    except SymbolInputError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    root = args.root or args.data_dir / "raw" / "yfinance"
    log_path = args.log_path or root / "fetch_log.jsonl"
    try:
        result = run_fetch_history(symbols, root, log_path, sleep, clock, fetch)
    except RateLimitStreakError as error:
        print("error: batch stopped on rate limit", file=sys.stderr)
        print(_format_counts(error), file=sys.stderr)
        print(f"not attempted: {len(error.not_attempted)}", file=sys.stderr)
        print("rerun the same command to resume", file=sys.stderr)
        return EXIT_FAILED
    except KeyboardInterrupt:
        print("interrupted; rerun the same command to resume", file=sys.stderr)
        return EXIT_INTERRUPTED
    print(_format_counts(result))
    return EXIT_FAILED if result.failed else EXIT_OK


def make_ingest_corporate_actions_registrar(clock: Clock) -> Registrar:
    """Registrar of ``data ingest-corporate-actions``; the clock is injected."""

    def register(subparsers) -> None:
        parser = subparsers.add_parser(
            "ingest-corporate-actions",
            help="ingest splits and dividends from raw yfinance files (idempotent)",
        )
        parser.add_argument(
            "--data-dir",
            type=Path,
            default=Path("data"),
            help="data directory (default: data); input in <data-dir>/raw/yfinance, "
            "store in <data-dir>/corporate_actions/corporate_actions.parquet",
        )
        parser.add_argument("--raw-dir", type=Path, help="override the raw input")
        parser.add_argument("--store-path", type=Path, help="override the store file")
        parser.set_defaults(
            handler=lambda args: _run_ingest_corporate_actions(args, clock)
        )

    return register


def _run_ingest_corporate_actions(args: argparse.Namespace, clock: Clock) -> int:
    raw_dir = args.raw_dir or args.data_dir / "raw" / "yfinance"
    store_path = (
        args.store_path
        or args.data_dir / "corporate_actions" / "corporate_actions.parquet"
    )
    ingester = CorporateActionsIngester(
        RawSnapshotReader(),
        ActionExtractor(),
        CorporateActionsStore(store_path),
        clock,
    )
    try:
        result = ingest_directory(raw_dir, ingester)
    except RawDirectoryError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    except KeyboardInterrupt:
        print("interrupted; stored rows are valid, rerun to continue", file=sys.stderr)
        return EXIT_INTERRUPTED
    for failure in result.failures:
        print(f"{failure.file_name}: {failure.message}", file=sys.stderr)
    print(f"ok={result.ok} failed={result.failed}")
    return EXIT_FAILED if result.failed else EXIT_OK


def _source_url(text: str) -> SourceUrl:
    url, separator, retrieved_at = text.rpartition("=")
    if not separator or not url.strip() or not retrieved_at.strip():
        raise argparse.ArgumentTypeError(f"expected URL=RETRIEVED_AT, got {text!r}")
    return SourceUrl(url, retrieved_at)


def make_snapshot_freeze_registrar(clock: Clock) -> Registrar:
    """Registrar of ``data snapshot-freeze``; the clock is injected."""

    def register(subparsers) -> None:
        parser = subparsers.add_parser(
            "snapshot-freeze",
            help="freeze a build directory into an immutable snapshot",
        )
        parser.add_argument("build_dir", type=Path, help="build directory to freeze")
        parser.add_argument(
            "--data-dir",
            type=Path,
            default=Path("data"),
            help="data directory (default: data); snapshots go to <data-dir>/snapshots",
        )
        parser.add_argument(
            "--snapshots-root", type=Path, help="override the snapshots root"
        )
        parser.add_argument("--provider-name", required=True, help="data provider name")
        parser.add_argument(
            "--provider-version", required=True, help="data provider version"
        )
        parser.add_argument(
            "--universe-snapshot-id", required=True, help="universe snapshot id"
        )
        parser.add_argument(
            "--normalization-version", required=True, help="normalization version"
        )
        parser.add_argument(
            "--adjustment-mode",
            required=True,
            action="append",
            type=AdjustmentMode,
            choices=list(AdjustmentMode),
            help="adjustment mode of the data (repeatable, order kept)",
        )
        parser.add_argument(
            "--source-url",
            action="append",
            type=_source_url,
            default=[],
            metavar="URL=RETRIEVED_AT",
            help="source URL and retrieval time (repeatable, optional)",
        )
        parser.set_defaults(handler=lambda args: _run_snapshot_freeze(args, clock))

    return register


def _run_snapshot_freeze(args: argparse.Namespace, clock: Clock) -> int:
    root = args.snapshots_root or args.data_dir / "snapshots"
    try:
        BuildDirScanner().scan(args.build_dir)
        metadata = SnapshotMetadata(
            provider_name=args.provider_name,
            provider_version=args.provider_version,
            source_urls=args.source_url,
            universe_snapshot_id=args.universe_snapshot_id,
            adjustment_modes=args.adjustment_mode,
            calendar_source=read_calendar_source(args.build_dir),
            normalization_version=args.normalization_version,
        )
        snapshot = freeze(args.build_dir, root, metadata, clock)
    except SnapshotError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    except KeyboardInterrupt:
        print("interrupted; no snapshot was created", file=sys.stderr)
        return EXIT_INTERRUPTED
    print(snapshot.name)
    return EXIT_OK


def _iso_date(text: str) -> date:
    try:
        if len(text) != 10:
            raise ValueError(text)
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"expected an ISO date YYYY-MM-DD, got {text!r}"
        ) from None


def make_quality_report_registrar(calendar: TradingCalendar, clock: Clock) -> Registrar:
    """Registrar of ``data quality-report``; calendar and clock are injected."""

    def register(subparsers) -> None:
        parser = subparsers.add_parser(
            "quality-report",
            help="write quality_report.json from the stored raw fetches",
        )
        parser.add_argument(
            "--start", required=True, type=_iso_date, help="first session (ISO date)"
        )
        parser.add_argument(
            "--end", required=True, type=_iso_date, help="last session (ISO date)"
        )
        parser.add_argument(
            "--data-dir",
            type=Path,
            default=Path("data"),
            help="data directory (default: data); fetch log in "
            "<data-dir>/raw/yfinance/fetch_log.jsonl, actions in "
            "<data-dir>/corporate_actions/corporate_actions.parquet, output "
            "<data-dir>/quality/quality_report.json",
        )
        parser.add_argument("--log-path", type=Path, help="override the fetch log")
        parser.add_argument(
            "--actions-path", type=Path, help="override the actions store file"
        )
        parser.add_argument("--output", type=Path, help="override the output file")
        parser.set_defaults(
            handler=lambda args: _run_quality_report(args, calendar, clock),
            parser=parser,
        )

    return register


def _run_quality_report(
    args: argparse.Namespace, calendar: TradingCalendar, clock: Clock
) -> int:
    if args.start > args.end:
        args.parser.error(f"--start {args.start} is after --end {args.end}")
    data_dir: Path = args.data_dir
    inputs = QualityReportInputs(
        fetch_log_path=args.log_path
        or data_dir / "raw" / "yfinance" / "fetch_log.jsonl",
        actions_path=args.actions_path
        or data_dir / "corporate_actions" / "corporate_actions.parquet",
        calendar=calendar,
        start=args.start,
        end=args.end,
        clock=clock,
    )
    output = args.output or data_dir / "quality" / "quality_report.json"
    try:
        report = QualityReportJob().run(inputs)
        write_quality_report(report, output)
    except (QualityReportJobError, CalendarRangeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    except KeyboardInterrupt:
        print("interrupted; no report was written", file=sys.stderr)
        return EXIT_INTERRUPTED
    print(output)
    return EXIT_OK


def _format_counts(result) -> str:
    return (
        f"ok={result.ok} failed={result.failed} skipped={result.skipped} "
        f"corrupt_log_lines={result.corrupt_log_lines}"
    )


DATA_REGISTRARS: list[Registrar] = [
    _register_snapshot_verify,
    _register_universe_snapshot,
    make_download_nasdaq_trader_registrar(UrllibHttpClient, _utc_now),
    make_fetch_history_registrar(yfinance_fetch, time.sleep, _utc_now),
    make_ingest_corporate_actions_registrar(_utc_now),
    make_snapshot_freeze_registrar(_utc_now),
    make_quality_report_registrar(NyseCalendar(), _utc_now),
]

REGISTRARS: list[Registrar] = [
    _register_version,
    _register_data,
    _register_screen,
    _register_backtest,
]


def build_parser(registrars: Sequence[Registrar] = ()) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="screener",
        description="Weekly pre-breakout stock screener and backtest engine.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    for register in registrars or REGISTRARS:
        register(subparsers)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    handler: Handler | None = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return EXIT_USAGE
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
