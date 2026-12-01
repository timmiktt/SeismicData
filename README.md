# SeismicData: miniSEED to SQLite to Helicorder Dashboard

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/timmiktt/SeismicData/blob/main/notebooks/main.ipynb)
[![Tests](https://github.com/timmiktt/SeismicData/actions/workflows/tests.yml/badge.svg)](https://github.com/timmiktt/SeismicData/actions/workflows/tests.yml)

Imports three days of miniSEED (Standard for the Exchange of Earthquake Data) waveform data from
station **CC.SEP** (channel EHZ, 100 Hz) on the lava dome of Mount St. Helens, Washington, stores it in a normalised SQLite database, looks up
station coordinates from the IRIS (Incorporated Research Institutions for Seismology) FDSN
(International Federation of Digital Seismograph Networks) station service, and produces a static
dashboard with a title, a metadata panel, a station map and 24-hour helicorder plots.

![Dashboard](docs/dashboard.png)

## Quick start (Google Colab)

1. Click the **Open in Colab** badge above (or open `notebooks/main.ipynb` from GitHub in Colab).
2. **Runtime > Run all**.

The first cell clones this repository and installs the package; no uploads are needed. The data
files are in `data/raw/`; if they are missing, the notebook downloads them from the original
assignment repository ([CHIGHT-USGS/SeismicData](https://github.com/CHIGHT-USGS/SeismicData)).

## Run locally

```bash
git clone https://github.com/timmiktt/SeismicData.git
cd SeismicData
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest                     # run the tests
jupyter notebook notebooks/main.ipynb
```

## Repository layout

```
SeismicData/
├── data/raw/                 SEP01.mseed, SEP02.mseed, SEP03.mseed (evaluation data)
├── docs/dashboard.png        dashboard image shown in this README
├── notebooks/main.ipynb      end-to-end workflow (Colab entry point)
├── src/seismic_sep/
│   ├── mseed_io.py           read miniSEED, file metadata, data download fallback
│   ├── schema.sql            database schema (tables, constraints, indexes, views)
│   ├── db.py                 schema creation, idempotent loading, queries
│   ├── iris.py               IRIS FDSN station service client and station selection
│   ├── helicorder.py         helicorder plot (min/max envelope rendering)
│   ├── station_map.py        station map with optional OpenTopoMap basemap
│   └── dashboard.py          composes the one-page dashboard
├── tests/                    pytest suite (database, IRIS, helicorder, dashboard)
├── .github/workflows/        GitHub Actions: run tests on every push
├── pyproject.toml            package metadata and dependencies
├── requirements.txt          runtime dependencies (same list as pyproject.toml)
└── LICENSE
```

## Database design

```mermaid
erDiagram
    network ||--o{ station : has
    station ||--o{ channel : has
    channel ||--o{ trace_segment : records
    source_file ||--o{ trace_segment : contains
    trace_segment ||--o{ waveform_chunk : "stored as"

    network {
        INTEGER network_id PK
        TEXT code UK
    }
    station {
        INTEGER station_id PK
        INTEGER network_id FK
        TEXT code
        TEXT site_name
        REAL latitude
        REAL longitude
        REAL elevation_m
    }
    channel {
        INTEGER channel_id PK
        INTEGER station_id FK
        TEXT location_code
        TEXT code
        REAL sample_rate_hz
    }
    source_file {
        INTEGER file_id PK
        TEXT file_name
        TEXT sha256 UK
        INTEGER size_bytes
        TEXT encoding
        INTEGER record_length
        TEXT byte_order
        TEXT imported_at
    }
    trace_segment {
        INTEGER segment_id PK
        INTEGER channel_id FK
        INTEGER file_id FK
        INTEGER start_time_ns
        INTEGER npts
        TEXT quality
    }
    waveform_chunk {
        INTEGER segment_id PK, FK
        INTEGER sample_offset PK
        BLOB samples
    }
```

| Table | Primary key | Natural key (UNIQUE) | Notes |
|---|---|---|---|
| `network` | `network_id` | `code` | e.g. CC |
| `station` | `station_id` | (`network_id`, `code`) | coordinates from IRIS, range-checked |
| `channel` | `channel_id` | (`station_id`, `location_code`, `code`) | sample rate > 0 |
| `source_file` | `file_id` | `sha256` | makes imports idempotent |
| `trace_segment` | `segment_id` | (`channel_id`, `start_time_ns`) | one gap-free run of samples |
| `waveform_chunk` | (`segment_id`, `sample_offset`) | | up to 60 s of int32 samples per row |

* **Normal form.** The schema is in Third Normal Form: every non-key attribute depends only on its
  table's key. Values that can be derived are not stored. A segment's end time is
  `start + (npts - 1) / sample_rate` and is computed in the `v_trace_segment` view, so it can never
  disagree with the data. Likewise, the number of samples in a chunk is `length(samples) / 4`.
* **Constraints.** Primary and foreign keys (enforced with `PRAGMA foreign_keys = ON`), `UNIQUE`
  natural keys, `NOT NULL`, and `CHECK` rules: SEED code formats, latitude and longitude ranges,
  positive sample rate, data quality flag in D/R/Q/M, and a non-empty sample blob whose length is a
  multiple of 4 bytes. The loader also rejects files that mix record formats and values outside the
  32-bit integer range.
* **Time.** Stored as integer nanoseconds since the Unix epoch (UTC) to avoid floating point error.
* **Blank location codes.** miniSEED writes an empty location as `--`; it is stored as `''` so
  there is one canonical value.
* **Sample storage.** Storing each of the ~26 million samples as its own row would be the most
  literal design but makes SQLite large and slow. Samples are instead stored losslessly in 60-second
  chunks (about 4,300 rows), which loads in about a second. The notebook verifies that data read back
  from the database is identical to the source files.

## Visualization

* **Helicorders** are drawn from database data, one panel per UTC day, one row per hour. Each row is
  reduced to a min/max envelope per pixel column, which keeps every peak while drawing only a few
  thousand points instead of 360,000. Gaps are left blank. A 0.5 Hz high-pass filter removes drift.
  All days share one amplitude scale (printed in each title) so they can be compared, and traces are
  clipped at half a row so neighbouring rows never overlap.
* **Metadata panel**: channel, sample rate, record format, and per file the time span, size, number
  of gap-free segments, samples, missing seconds, coverage and data quality flag.
* **Map**: red triangle for the station in the miniSEED data, blue for additional IRIS stations
  (HOA, SUG). Because station codes are only unique within a network, the lookup prefers the same
  network as the data, an epoch active on the recording dates, and the closest location.
* Basemap tiles are from [OpenTopoMap](https://opentopomap.org) (map data
  [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors). Without internet access
  the map is drawn without tiles.

## Data sources

* Waveforms: [CHIGHT-USGS/SeismicData](https://github.com/CHIGHT-USGS/SeismicData)
* Station metadata: [IRIS FDSN station web service](http://service.iris.edu/fdsnws/station/1/)

## License

[MIT](LICENSE)
