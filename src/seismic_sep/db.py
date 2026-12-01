"""SQLite database: schema creation, data loading and queries."""

from __future__ import annotations

import sqlite3
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

import numpy as np
import obspy
from obspy import UTCDateTime

from .mseed_io import MseedFile

if TYPE_CHECKING:
    from .iris import StationInfo

#: Samples per waveform_chunk row: 60 s at 100 Hz.
DEFAULT_CHUNK_SIZE = 6000
_SAMPLE_DTYPE = np.dtype("<i4")
_INT32 = np.iinfo(np.int32)
_NS_PER_DAY = 86_400 * 10**9


# --------------------------------------------------------------------------- #
# Connection and schema
# --------------------------------------------------------------------------- #
def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    """Open a connection with foreign-key enforcement switched on."""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create_schema(conn: sqlite3.Connection) -> None:
    """Create all tables, indexes and views (safe to call repeatedly)."""
    ddl = resources.files(__package__).joinpath("schema.sql").read_text()
    conn.executescript(ddl)


# --------------------------------------------------------------------------- #
# "Get or create" helpers for the dimension tables
# --------------------------------------------------------------------------- #
def _location_code(raw: str) -> str:
    """Normalize the miniSEED blank location code ("--" or "") to ""."""
    return "" if raw in ("", "--") else raw


def get_or_create_network(conn: sqlite3.Connection, code: str) -> int:
    """Return the id of the network with this code, inserting it if new."""
    conn.execute("INSERT OR IGNORE INTO network (code) VALUES (?)", (code,))
    return conn.execute(
        "SELECT network_id FROM network WHERE code = ?", (code,)
    ).fetchone()[0]


def get_or_create_station(conn: sqlite3.Connection, network: str, code: str) -> int:
    """Return the id of the station, creating it and its network if new."""
    network_id = get_or_create_network(conn, network)
    conn.execute(
        "INSERT OR IGNORE INTO station (network_id, code) VALUES (?, ?)",
        (network_id, code),
    )
    return conn.execute(
        "SELECT station_id FROM station WHERE network_id = ? AND code = ?",
        (network_id, code),
    ).fetchone()[0]


def get_or_create_channel(
    conn: sqlite3.Connection, station_id: int, location: str, code: str, sample_rate: float
) -> int:
    """Return the id of the channel, creating it if new; refuse a different sample rate."""
    conn.execute(
        """INSERT OR IGNORE INTO channel (station_id, location_code, code, sample_rate_hz)
           VALUES (?, ?, ?, ?)""",
        (station_id, location, code, sample_rate),
    )
    row = conn.execute(
        """SELECT channel_id, sample_rate_hz FROM channel
           WHERE station_id = ? AND location_code = ? AND code = ?""",
        (station_id, location, code),
    ).fetchone()
    if not np.isclose(row["sample_rate_hz"], sample_rate):
        raise ValueError(
            f"Sample rate {sample_rate} Hz conflicts with stored "
            f"{row['sample_rate_hz']} Hz for channel {code}"
        )
    return row["channel_id"]


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
def _chunks(data: np.ndarray, size: int) -> Iterable[tuple[int, np.ndarray]]:
    for offset in range(0, len(data), size):
        yield offset, data[offset : offset + size]


def _check_int32(trace: obspy.Trace) -> None:
    """Samples are stored as 32-bit integers; refuse anything that would not fit."""
    data = trace.data
    if data.dtype.kind != "i":
        raise TypeError(f"{trace.id}: expected integer counts, got {data.dtype}")
    if data.dtype.itemsize > 4 and data.size and (data.min() < _INT32.min or data.max() > _INT32.max):
        raise ValueError(f"{trace.id}: sample values exceed the 32-bit integer range")


def load_mseed(
    conn: sqlite3.Connection, mseed: MseedFile, chunk_size: int = DEFAULT_CHUNK_SIZE
) -> bool:
    """Load one parsed miniSEED file in a single transaction.

    Returns ``False`` (and changes nothing) if a file with identical content
    was already loaded, so running the import twice is harmless.
    """
    if conn.execute(
        "SELECT 1 FROM source_file WHERE sha256 = ?", (mseed.sha256,)
    ).fetchone():
        return False

    with conn:  # commits on success, rolls back on any exception
        file_id = conn.execute(
            """INSERT INTO source_file
                   (file_name, sha256, size_bytes, encoding, record_length, byte_order)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (mseed.path.name, mseed.sha256, mseed.size_bytes,
             mseed.encoding, mseed.record_length, mseed.byte_order),
        ).lastrowid

        for trace in mseed.stream:
            st = trace.stats
            _check_int32(trace)

            station_id = get_or_create_station(conn, st.network, st.station)
            channel_id = get_or_create_channel(
                conn, station_id, _location_code(st.location), st.channel, st.sampling_rate
            )
            segment_id = conn.execute(
                """INSERT INTO trace_segment
                       (channel_id, file_id, start_time_ns, npts, quality)
                   VALUES (?, ?, ?, ?, ?)""",
                (channel_id, file_id, st.starttime.ns, st.npts, st.mseed.dataquality),
            ).lastrowid

            data = trace.data.astype(_SAMPLE_DTYPE, copy=False)
            conn.executemany(
                """INSERT INTO waveform_chunk (segment_id, sample_offset, samples)
                   VALUES (?, ?, ?)""",
                (
                    (segment_id, offset, chunk.tobytes())
                    for offset, chunk in _chunks(data, chunk_size)
                ),
            )
    return True


def upsert_station_metadata(conn: sqlite3.Connection, stations: Iterable[StationInfo]) -> None:
    """Insert or update station coordinates (objects from :mod:`seismic_sep.iris`)."""
    with conn:
        for s in stations:
            station_id = get_or_create_station(conn, s.network, s.station)
            conn.execute(
                """UPDATE station
                   SET site_name = ?, latitude = ?, longitude = ?, elevation_m = ?
                   WHERE station_id = ?""",
                (s.site_name, s.latitude, s.longitude, s.elevation_m, station_id),
            )


# --------------------------------------------------------------------------- #
# Queries
# --------------------------------------------------------------------------- #
def channels_with_data(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Distinct network/station/location/channel combinations that have samples."""
    return conn.execute(
        """SELECT DISTINCT network, station, location, channel, sample_rate_hz
           FROM v_trace_segment ORDER BY network, station, location, channel"""
    ).fetchall()


def read_stream(
    conn: sqlite3.Connection,
    network: str,
    station: str,
    location: str,
    channel: str,
    starttime: UTCDateTime | None = None,
    endtime: UTCDateTime | None = None,
) -> obspy.Stream:
    """Rebuild an ObsPy Stream from the database (one Trace per segment).

    Segments overlapping ``[starttime, endtime]`` are returned whole; trim the
    result if exact limits are needed.
    """
    location = _location_code(location)
    t0 = starttime.ns if starttime is not None else -(2**62)
    t1 = endtime.ns if endtime is not None else 2**62
    segments = conn.execute(
        """SELECT segment_id, start_time_ns, npts, sample_rate_hz
           FROM v_trace_segment
           WHERE network = ? AND station = ? AND location = ? AND channel = ?
             AND end_time_ns >= ? AND start_time_ns <= ?
           ORDER BY start_time_ns""",
        (network, station, location, channel, t0, t1),
    ).fetchall()

    stream = obspy.Stream()
    for seg in segments:
        blobs = conn.execute(
            """SELECT samples FROM waveform_chunk
               WHERE segment_id = ? ORDER BY sample_offset""",
            (seg["segment_id"],),
        ).fetchall()
        data = np.frombuffer(b"".join(b["samples"] for b in blobs), dtype=_SAMPLE_DTYPE)
        if len(data) != seg["npts"]:
            raise ValueError(f"Segment {seg['segment_id']}: sample count mismatch")
        stream += obspy.Trace(
            data=data.copy(),
            header={
                "network": network,
                "station": station,
                "location": location,
                "channel": channel,
                "sampling_rate": seg["sample_rate_hz"],
                "starttime": UTCDateTime(ns=seg["start_time_ns"]),
            },
        )
    return stream


def file_summary(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Per-file statistics used in the metadata panel.

    ``gap_s`` is the recording time missing between the first and last sample:
    the span covered minus the time the samples actually account for.
    """
    return conn.execute(
        """SELECT v.file_name, v.network, v.station, v.location, v.channel,
                  v.sample_rate_hz, f.size_bytes,
                  COUNT(*)              AS segments,
                  SUM(v.npts)           AS samples,
                  MIN(v.start_time_ns)  AS first_ns,
                  MAX(v.end_time_ns)    AS last_ns,
                  GROUP_CONCAT(DISTINCT v.quality) AS quality,
                  (MAX(v.end_time_ns) - MIN(v.start_time_ns)) / 1e9
                      + 1.0 / v.sample_rate_hz
                      - SUM(v.npts) / v.sample_rate_hz AS gap_s
           FROM v_trace_segment v
           JOIN source_file f ON f.file_id = v.file_id
           GROUP BY v.file_id, v.network, v.station, v.location, v.channel
           ORDER BY first_ns"""
    ).fetchall()


def days_with_data(
    conn: sqlite3.Connection, network: str, station: str, location: str, channel: str
) -> list[UTCDateTime]:
    """Start (00:00 UTC) of every day on which a segment of the channel begins."""
    rows = conn.execute(
        """SELECT DISTINCT start_time_ns / ? AS day FROM v_trace_segment
           WHERE network = ? AND station = ? AND location = ? AND channel = ?
           ORDER BY day""",
        (_NS_PER_DAY, network, station, _location_code(location), channel),
    ).fetchall()
    return [UTCDateTime(ns=r["day"] * _NS_PER_DAY) for r in rows]


def stations(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """All stations with coordinates and whether waveform data is stored."""
    return conn.execute(
        """SELECT n.code AS network, s.code AS station, s.site_name,
                  s.latitude, s.longitude, s.elevation_m,
                  EXISTS (SELECT 1 FROM channel c
                          JOIN trace_segment t ON t.channel_id = c.channel_id
                          WHERE c.station_id = s.station_id) AS has_data
           FROM station s JOIN network n ON n.network_id = s.network_id
           ORDER BY has_data DESC, n.code, s.code"""
    ).fetchall()
