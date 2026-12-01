-- Seismic waveform database schema (SQLite).
--
-- Design goals
--   * Third Normal Form: every non-key column depends on the key, the whole key,
--     and nothing but the key. Values that can be calculated are NOT stored:
--     segment end time is computed in the v_trace_segment view, and the
--     number of samples in a chunk is length(samples) / 4.
--   * Integrity is enforced by the database itself: primary keys, foreign keys,
--     UNIQUE natural keys, NOT NULL and CHECK constraints.
--
-- Hierarchy (follows the SEED/FDSN naming model):
--   network 1--* station 1--* channel 1--* trace_segment 1--* waveform_chunk
--   source_file 1--* trace_segment

PRAGMA foreign_keys = ON;

-- A seismic network, e.g. CC (Cascades Volcano Observatory).
CREATE TABLE IF NOT EXISTS network (
    network_id   INTEGER PRIMARY KEY,
    code         TEXT    NOT NULL UNIQUE
                         CHECK (length(code) BETWEEN 1 AND 2 AND code = upper(code))
);

-- A station within a network. Coordinates come from the IRIS FDSN station
-- service and may be unknown (NULL) until that lookup has been made.
CREATE TABLE IF NOT EXISTS station (
    station_id   INTEGER PRIMARY KEY,
    network_id   INTEGER NOT NULL REFERENCES network (network_id) ON DELETE CASCADE,
    code         TEXT    NOT NULL
                         CHECK (length(code) BETWEEN 1 AND 5 AND code = upper(code)),
    site_name    TEXT,
    latitude     REAL    CHECK (latitude  BETWEEN -90  AND 90),
    longitude    REAL    CHECK (longitude BETWEEN -180 AND 180),
    elevation_m  REAL,
    UNIQUE (network_id, code)
);

-- A recording channel at a station, e.g. channel EHZ with a blank location code.
-- In miniSEED an empty location code is commonly written as "--"; it is
-- stored here as an empty string so there is exactly one representation.
CREATE TABLE IF NOT EXISTS channel (
    channel_id        INTEGER PRIMARY KEY,
    station_id        INTEGER NOT NULL REFERENCES station (station_id) ON DELETE CASCADE,
    location_code     TEXT    NOT NULL DEFAULT ''
                              CHECK (length(location_code) <= 2),
    code              TEXT    NOT NULL
                              CHECK (length(code) = 3 AND code = upper(code)),
    sample_rate_hz    REAL    NOT NULL CHECK (sample_rate_hz > 0),
    UNIQUE (station_id, location_code, code)
);

-- One row per imported miniSEED file. The SHA-256 hash makes imports
-- idempotent: the same file content can never be loaded twice.
CREATE TABLE IF NOT EXISTS source_file (
    file_id        INTEGER PRIMARY KEY,
    file_name      TEXT    NOT NULL,
    sha256         TEXT    NOT NULL UNIQUE CHECK (length(sha256) = 64),
    size_bytes     INTEGER NOT NULL CHECK (size_bytes > 0),
    encoding       TEXT    NOT NULL,
    record_length  INTEGER NOT NULL CHECK (record_length > 0),
    byte_order     TEXT    NOT NULL CHECK (byte_order IN ('<', '>')),
    imported_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- One continuous (gap-free) run of samples. Start time is stored as integer
-- nanoseconds since the Unix epoch (UTC) to avoid floating point rounding.
-- End time is derived: start + (npts - 1) / sample_rate (see v_trace_segment).
CREATE TABLE IF NOT EXISTS trace_segment (
    segment_id     INTEGER PRIMARY KEY,
    channel_id     INTEGER NOT NULL REFERENCES channel (channel_id) ON DELETE CASCADE,
    file_id        INTEGER NOT NULL REFERENCES source_file (file_id) ON DELETE CASCADE,
    start_time_ns  INTEGER NOT NULL,
    npts           INTEGER NOT NULL CHECK (npts > 0),
    quality        TEXT    NOT NULL CHECK (quality IN ('D', 'R', 'Q', 'M')),
    UNIQUE (channel_id, start_time_ns)
);

-- Samples of a segment, split into fixed-size chunks so that a day of
-- 100 Hz data is a few thousand rows rather than millions.
-- `samples` holds little-endian 32-bit integer counts (4 bytes each). The
-- number of samples in a chunk is derived as length(samples) / 4, not stored.
CREATE TABLE IF NOT EXISTS waveform_chunk (
    segment_id     INTEGER NOT NULL REFERENCES trace_segment (segment_id) ON DELETE CASCADE,
    sample_offset  INTEGER NOT NULL CHECK (sample_offset >= 0),
    samples        BLOB    NOT NULL
                           CHECK (length(samples) > 0 AND length(samples) % 4 = 0),
    PRIMARY KEY (segment_id, sample_offset)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS ix_station_network  ON station (network_id);
CREATE INDEX IF NOT EXISTS ix_channel_station  ON channel (station_id);
CREATE INDEX IF NOT EXISTS ix_segment_file     ON trace_segment (file_id);

-- Convenience view: fully qualified segment with derived end time.
CREATE VIEW IF NOT EXISTS v_trace_segment AS
SELECT
    s.segment_id,
    s.file_id,
    n.code  AS network,
    st.code AS station,
    c.location_code AS location,
    c.code  AS channel,
    c.sample_rate_hz,
    f.file_name,
    s.start_time_ns,
    s.start_time_ns + CAST(round((s.npts - 1) * 1e9 / c.sample_rate_hz) AS INTEGER)
            AS end_time_ns,
    s.npts,
    s.quality
FROM trace_segment s
JOIN channel     c  ON c.channel_id  = s.channel_id
JOIN station     st ON st.station_id = c.station_id
JOIN network     n  ON n.network_id  = st.network_id
JOIN source_file f  ON f.file_id     = s.file_id;
