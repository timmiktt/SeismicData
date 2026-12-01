from pathlib import Path

import numpy as np
import obspy
import pytest
from obspy import UTCDateTime

from seismic_sep import db

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"


@pytest.fixture
def conn():
    connection = db.connect(":memory:")
    db.create_schema(connection)
    yield connection
    connection.close()


@pytest.fixture
def synthetic_mseed(tmp_path) -> Path:
    """A small STEIM2 miniSEED file with one gap (two segments)."""
    rng = np.random.default_rng(0)
    t0 = UTCDateTime("2023-11-11T00:00:00")
    header = dict(network="CC", station="SEP", location="", channel="EHZ",
                  sampling_rate=100.0, mseed={"dataquality": "D"})
    st = obspy.Stream([
        obspy.Trace(rng.integers(-500, 500, 15000, dtype=np.int32), dict(header, starttime=t0)),
        obspy.Trace(rng.integers(-500, 500, 9000, dtype=np.int32), dict(header, starttime=t0 + 200)),
    ])
    path = tmp_path / "synthetic.mseed"
    st.write(str(path), format="MSEED", encoding="STEIM2", reclen=4096)
    return path
