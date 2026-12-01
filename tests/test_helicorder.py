import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import obspy
from obspy import UTCDateTime

import pytest

from seismic_sep.helicorder import counts_per_row, day_matrix, envelope, plot_helicorder


def _trace(start, n, value=1):
    return obspy.Trace(np.full(n, value, dtype=np.float32),
                       {"sampling_rate": 10.0, "starttime": start})


def test_day_matrix_leaves_gaps_as_nan():
    t0 = UTCDateTime("2023-11-11")
    st = obspy.Stream([_trace(t0, 50), _trace(t0 + 10, 50)])  # gap 5 s to 10 s
    grid = day_matrix(st, t0, 10.0, row_seconds=10, n_rows=2)
    assert grid.shape == (2, 100)
    assert np.isfinite(grid[0, :50]).all()
    assert np.isnan(grid[0, 50:]).all()
    assert np.isfinite(grid[1, :50]).all()


def test_envelope_keeps_peaks():
    rows = np.zeros((1, 100), dtype=np.float32)
    rows[0, 37] = 9
    lo, hi = envelope(rows, bins=10)
    assert hi.max() == 9 and lo.min() == 0


def test_counts_per_row_is_shared_across_streams():
    quiet = obspy.Stream([_trace(UTCDateTime(0), 1000, value=1)])
    loud = obspy.Stream([_trace(UTCDateTime(0), 1000, value=10)])
    shared = counts_per_row([quiet, loud], fill=0.5)
    assert shared == pytest.approx(20.0)  # 99.5th percentile of |data| is 10


def test_plot_helicorder_clips_to_avoid_overlap():
    t0 = UTCDateTime("2023-11-11")
    rng = np.random.default_rng(1)
    st = obspy.Stream([obspy.Trace(rng.normal(size=86400).astype(np.float32),
                                   {"sampling_rate": 1.0, "starttime": t0})])
    fig, ax = plt.subplots()
    plot_helicorder(ax, st, t0, row_counts=0.01, bins_per_row=360, clip_rows=0.5)
    assert len(ax.collections) == 24
    first_row = ax.collections[0].get_paths()[0].vertices[:, 1]
    assert first_row.max() <= 0.5 + 1e-6 and first_row.min() >= -0.5 - 1e-6
    plt.close(fig)
