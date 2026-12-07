"""Downloader that stores raw Nasdaq Trader symbol files with provenance.

Three injected pieces keep concerns apart: an ``HttpClient`` (network), a
``Clock`` (time) and a ``SnapshotStore`` (disk). ``download_nasdaq_trader``
wires them together. Bytes are stored untouched; decoding and parsing belong
to ``screener.universe.nasdaq_trader``.
"""

import hashlib
import json
import shutil
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

BASE_URL = "https://www.nasdaqtrader.com/dynamic/symdir/"
FILE_NAMES = ("nasdaqlisted.txt", "otherlisted.txt")
DEFAULT_ROOT = Path("data/raw/nasdaq_trader")
_TIMEOUT_SECONDS = 30


class NasdaqTraderDownloadError(Exception):
    """Base class for download failures."""


class UnexpectedStatusError(NasdaqTraderDownloadError):
    def __init__(self, url: str, status: int) -> None:
        super().__init__(f"{url} returned HTTP {status}, expected 200")
        self.url = url
        self.status = status


class EmptyBodyError(NasdaqTraderDownloadError):
    def __init__(self, url: str) -> None:
        super().__init__(f"{url} returned an empty body")
        self.url = url


class NetworkError(NasdaqTraderDownloadError):
    def __init__(self, url: str, reason: object) -> None:
        super().__init__(f"{url} could not be fetched: {reason}")
        self.url = url


class SnapshotExistsError(NasdaqTraderDownloadError):
    def __init__(self, directory: Path) -> None:
        super().__init__(f"snapshot directory already exists: {directory}")
        self.directory = directory


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes


class HttpClient(Protocol):
    def get(self, url: str) -> HttpResponse: ...


Clock = Callable[[], datetime]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        return None


class UrllibHttpClient:
    """Standard-library client. Redirects and error statuses are reported, not followed."""

    def get(self, url: str) -> HttpResponse:
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(url, timeout=_TIMEOUT_SECONDS) as response:
                return HttpResponse(
                    response.status, dict(response.headers.items()), response.read()
                )
        except urllib.error.HTTPError as error:
            with error:
                return HttpResponse(
                    error.code, dict(error.headers.items()), error.read()
                )
        except (urllib.error.URLError, OSError) as error:
            reason = getattr(error, "reason", error)
            raise NetworkError(url, reason) from error


@dataclass(frozen=True)
class DownloadedFile:
    name: str
    url: str
    response: HttpResponse


def snapshot_dir_name(moment: datetime) -> str:
    """Filesystem-safe, chronologically sortable name, e.g. 20261202T143000Z."""
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


class SnapshotStore:
    """Writes one snapshot directory; leaves nothing behind on failure."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def directory_for(self, moment: datetime) -> Path:
        return self._root / snapshot_dir_name(moment)

    def ensure_absent(self, moment: datetime) -> None:
        directory = self.directory_for(moment)
        if directory.exists():
            raise SnapshotExistsError(directory)

    def write(self, moment: datetime, files: list[DownloadedFile]) -> Path:
        directory = self.directory_for(moment)
        self._root.mkdir(parents=True, exist_ok=True)
        try:
            directory.mkdir()
        except FileExistsError:
            raise SnapshotExistsError(directory) from None
        try:
            for file in files:
                self._write_file(directory, moment, file)
        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return directory

    @staticmethod
    def _write_file(directory: Path, moment: datetime, file: DownloadedFile) -> None:
        body = file.response.body
        (directory / file.name).write_bytes(body)
        provenance = {
            "url": file.url,
            "downloaded_at": moment.astimezone(UTC).isoformat(),
            "http_status": file.response.status,
            "headers": dict(file.response.headers),
            "sha256": hashlib.sha256(body).hexdigest(),
        }
        (directory / f"{file.name}.json").write_text(
            json.dumps(provenance, indent=2), encoding="utf-8"
        )


def _fetch(client: HttpClient, name: str) -> DownloadedFile:
    url = BASE_URL + name
    response = client.get(url)
    if response.status != 200:
        raise UnexpectedStatusError(url, response.status)
    if not response.body:
        raise EmptyBodyError(url)
    return DownloadedFile(name, url, response)


def download_nasdaq_trader(
    client: HttpClient,
    clock: Clock,
    root: Path = DEFAULT_ROOT,
) -> Path:
    """Download both symbol files into ``<root>/<timestamp>/`` and return that directory.

    All files are fetched and validated before anything is written, so a
    failure leaves no output for this run.
    """
    moment = clock()
    store = SnapshotStore(root)
    store.ensure_absent(moment)
    files = [_fetch(client, name) for name in FILE_NAMES]
    return store.write(moment, files)
