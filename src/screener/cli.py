"""Command line entrypoint: ``screener``.

Each command is registered by its own function listed in ``REGISTRARS``.
Adding a command or group means writing a registrar and appending it there;
existing registrars and ``main`` stay untouched.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import screener
from screener.data.snapshot_verify import SnapshotVerifyError, verify

Handler = Callable[[argparse.Namespace], int]
Registrar = Callable[["argparse._SubParsersAction[argparse.ArgumentParser]"], None]

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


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


def _register_screen(subparsers) -> None:
    _register_placeholder_group(subparsers, "screen", "Run the screener")


def _register_backtest(subparsers) -> None:
    _register_placeholder_group(subparsers, "backtest", "Run backtests")


DATA_REGISTRARS: list[Registrar] = [_register_snapshot_verify]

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
