"""Reading miniSEED files and collecting file-level metadata."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import obspy


@dataclass(frozen=True)
class MseedFile:
    """A parsed miniSEED file plus the metadata needed for the database."""

    path: Path
    sha256: str
    size_bytes: int
    encoding: str
    record_length: int
    byte_order: str
    stream: obspy.Stream


def sha256_of(path: Path, block_size: int = 1 << 20) -> str:
    """Return the hex SHA-256 digest of a file, read in blocks."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(block_size), b""):
            digest.update(block)
    return digest.hexdigest()


def read_mseed(path: str | Path) -> MseedFile:
    """Read one miniSEED file.

    Gaps are kept: each gap-free run of samples becomes its own Trace.
    """
    path = Path(path)
    stream = obspy.read(str(path), format="MSEED")
    if not stream:
        raise ValueError(f"{path} contains no traces")
    stream.sort(keys=["network", "station", "location", "channel", "starttime"])

    # These are stored once per file, so every trace in the file must agree.
    formats = {
        (tr.stats.mseed.encoding, int(tr.stats.mseed.record_length), tr.stats.mseed.byteorder)
        for tr in stream
    }
    if len(formats) != 1:
        raise ValueError(f"{path} mixes record formats {sorted(formats)}; not supported")
    encoding, record_length, byte_order = formats.pop()

    return MseedFile(
        path=path,
        sha256=sha256_of(path),
        size_bytes=path.stat().st_size,
        encoding=encoding,
        record_length=record_length,
        byte_order=byte_order,
        stream=stream,
    )


#: The evaluation files, as published in the assignment repository.
UPSTREAM_BASE_URL = "https://raw.githubusercontent.com/CHIGHT-USGS/SeismicData/main/SEP/"
UPSTREAM_FILES = ("SEP01.mseed", "SEP02.mseed", "SEP03.mseed")


def ensure_data(
    directory: str | Path,
    files: Iterable[str] = UPSTREAM_FILES,
    base_url: str = UPSTREAM_BASE_URL,
) -> Path:
    """Download any of ``files`` missing from ``directory`` from the upstream repository."""
    import requests

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name in files:
        target = directory / name
        if target.exists():
            continue
        resp = requests.get(base_url + name, timeout=120)
        resp.raise_for_status()
        target.write_bytes(resp.content)
    return directory


def find_mseed_files(directory: str | Path, pattern: str = "*.mseed") -> list[Path]:
    """Return the miniSEED files in ``directory`` in a stable (sorted) order."""
    files = sorted(Path(directory).glob(pattern))
    if not files:
        raise FileNotFoundError(f"No files matching {pattern!r} in {directory}")
    return files
