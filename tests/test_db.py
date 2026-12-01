import sqlite3

import numpy as np
import obspy
import pytest
from obspy import UTCDateTime

from seismic_sep import db, mseed_io
from conftest import DATA_DIR


def test_round_trip_is_lossless(conn, synthetic_mseed):
    original = obspy.read(str(synthetic_mseed))
    assert db.load_mseed(conn, mseed_io.read_mseed(synthetic_mseed), chunk_size=1000)

    restored = db.read_stream(conn, "CC", "SEP", "--", "EHZ")
    assert len(restored) == len(original) == 2
    for a, b in zip(sorted(restored, key=lambda t: t.stats.starttime),
                    sorted(original, key=lambda t: t.stats.starttime)):
        assert a.stats.starttime == b.stats.starttime
        np.testing.assert_array_equal(a.data, b.data)


def test_import_is_idempotent(conn, synthetic_mseed):
    parsed = mseed_io.read_mseed(synthetic_mseed)
    assert db.load_mseed(conn, parsed) is True
    assert db.load_mseed(conn, parsed) is False
    assert conn.execute("SELECT COUNT(*) FROM trace_segment").fetchone()[0] == 2


def test_blank_location_is_normalised(conn, synthetic_mseed):
    db.load_mseed(conn, mseed_io.read_mseed(synthetic_mseed))
    assert conn.execute("SELECT location_code FROM channel").fetchone()[0] == ""


def test_derived_end_time(conn, synthetic_mseed):
    db.load_mseed(conn, mseed_io.read_mseed(synthetic_mseed))
    row = conn.execute(
        "SELECT start_time_ns, end_time_ns, npts FROM v_trace_segment ORDER BY start_time_ns"
    ).fetchone()
    assert row["end_time_ns"] - row["start_time_ns"] == (row["npts"] - 1) * 10_000_000


@pytest.mark.parametrize(
    "sql, params",
    [
        ("INSERT INTO network (code) VALUES (?)", ("cc",)),                       # lower case
        ("INSERT INTO network (code) VALUES (?)", ("TOOLONG",)),                  # length
        ("INSERT INTO station (network_id, code) VALUES (?, ?)", (999, "XYZ")),   # missing FK
        ("INSERT INTO station (network_id, code, latitude) VALUES (1, 'A', 91)", ()),  # range
    ],
)
def test_constraints_reject_bad_rows(conn, sql, params):
    conn.execute("INSERT INTO network (code) VALUES ('CC')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, params)


@pytest.mark.parametrize("blob", [b"", b"\x00" * 6])  # empty, not a multiple of 4 bytes
def test_chunk_blob_length_is_checked(conn, synthetic_mseed, blob):
    db.load_mseed(conn, mseed_io.read_mseed(synthetic_mseed))
    seg = conn.execute("SELECT segment_id FROM trace_segment LIMIT 1").fetchone()[0]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO waveform_chunk VALUES (?, 999999, ?)", (seg, blob))


def test_values_outside_int32_are_rejected():
    trace = obspy.Trace(np.array([0, 2**40], dtype=np.int64))
    with pytest.raises(ValueError, match="32-bit"):
        db._check_int32(trace)


def test_file_summary_reports_gap(conn, synthetic_mseed):
    db.load_mseed(conn, mseed_io.read_mseed(synthetic_mseed))
    row = db.file_summary(conn)[0]
    # Segment 1 covers 0-150 s, segment 2 starts at 200 s: 50 s are missing.
    assert row["segments"] == 2 and row["quality"] == "D"
    assert row["gap_s"] == pytest.approx(50.0)


def test_days_with_data(conn, synthetic_mseed):
    db.load_mseed(conn, mseed_io.read_mseed(synthetic_mseed))
    assert db.days_with_data(conn, "CC", "SEP", "--", "EHZ") == [UTCDateTime("2023-11-11")]


@pytest.mark.skipif(not DATA_DIR.exists(), reason="sample data not present")
def test_real_files_load(conn):
    for path in mseed_io.find_mseed_files(DATA_DIR):
        db.load_mseed(conn, mseed_io.read_mseed(path))
    assert conn.execute("SELECT COUNT(*) FROM source_file").fetchone()[0] == 3
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
