"""Directory loop of ``data ingest-corporate-actions``.

Walks the top-level ``*.parquet`` files of a raw directory in sorted name
order, hands each to an ingester and collects per-file failures. It does not
know how a file is read or stored; that is the injected ingester's job.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from screener.data.corporate_actions import CorporateActionsError


class RawDirectoryError(Exception):
    """The raw directory is missing or is not a directory."""


class FileIngester(Protocol):
    def ingest(self, parquet_path: Path) -> None: ...


@dataclass(frozen=True)
class FileFailure:
    file_name: str
    message: str


@dataclass(frozen=True)
class IngestResult:
    ok: int = 0
    failures: list[FileFailure] = field(default_factory=list)

    @property
    def failed(self) -> int:
        return len(self.failures)


def list_raw_files(raw_dir: Path) -> list[Path]:
    if not raw_dir.is_dir():
        raise RawDirectoryError(f"raw directory not found: {raw_dir}")
    return sorted(p for p in raw_dir.glob("*.parquet") if p.is_file())


def ingest_directory(raw_dir: Path, ingester: FileIngester) -> IngestResult:
    ok = 0
    failures: list[FileFailure] = []
    for path in list_raw_files(raw_dir):
        try:
            ingester.ingest(path)
        except (CorporateActionsError, OSError, ValueError) as error:
            failures.append(FileFailure(path.name, str(error)))
        else:
            ok += 1
    return IngestResult(ok, failures)
