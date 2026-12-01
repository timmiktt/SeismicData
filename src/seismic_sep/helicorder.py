"""Helicorder ("drum recorder") plots drawn onto a Matplotlib Axes.

A day of data is cut into fixed rows (default one hour each) stacked top to
bottom. Plotting ~8.6 million samples per day directly would be slow, so each
row is reduced to a min/max envelope per horizontal bin, which keeps every peak
visible while drawing only a few thousand points. Gaps stay blank.
"""

from __future__ import annotations

import warnings
from typing import Iterable

import matplotlib.pyplot as plt
import numpy as np
import obspy
from obspy import UTCDateTime

#: Alternating trace colours, as on classic helicorder displays.
ROW_COLORS = ("#1f1f1f", "#c62828", "#1565c0", "#2e7d32")


def day_matrix(
    stream: obspy.Stream,
    day_start: UTCDateTime,
    sampling_rate: float,
    row_seconds: int,
    n_rows: int,
) -> np.ndarray:
    """Place the stream's samples on a regular (n_rows, samples_per_row) grid.

    Missing samples (gaps) are NaN.
    """
    per_row = int(round(row_seconds * sampling_rate))
    grid = np.full(n_rows * per_row, np.nan, dtype=np.float32)
    for tr in stream:
        start = int(round((tr.stats.starttime - day_start) * sampling_rate))
        lo, hi = max(start, 0), min(start + tr.stats.npts, grid.size)
        if lo < hi:
            grid[lo:hi] = tr.data[lo - start : hi - start]
    return grid.reshape(n_rows, per_row)


def envelope(rows: np.ndarray, bins: int) -> tuple[np.ndarray, np.ndarray]:
    """Min and max of each row over ``bins`` equal horizontal bins."""
    n_rows, per_row = rows.shape
    usable = per_row - per_row % bins
    blocks = rows[:, :usable].reshape(n_rows, bins, usable // bins)
    with warnings.catch_warnings():
        # "All-NaN slice" warnings are expected wherever there is a gap.
        warnings.simplefilter("ignore", category=RuntimeWarning)
        return np.nanmin(blocks, axis=2), np.nanmax(blocks, axis=2)


def preprocess(stream: obspy.Stream, freqmin: float | None = 0.5) -> obspy.Stream:
    """Remove the mean of each segment and optionally high-pass filter (copy)."""
    st = stream.copy()
    for tr in st:
        tr.data = tr.data.astype(np.float32)
    st.detrend("demean")
    if freqmin:
        st.filter("highpass", freq=freqmin, corners=2, zerophase=True)
    return st


def counts_per_row(
    streams: Iterable[obspy.Stream], percentile: float = 99.5, fill: float = 0.4
) -> float:
    """Amplitude (in counts) drawn as one full row spacing.

    Chosen so that the ``percentile`` of |amplitude| across *all* streams fills
    ``fill`` of a row. Using one value for every panel keeps days comparable.
    """
    data = np.concatenate([np.abs(tr.data) for st in streams for tr in st])
    reference = float(np.percentile(data, percentile)) if data.size else 0.0
    return (reference or 1.0) / fill


def plot_helicorder(
    ax: plt.Axes,
    stream: obspy.Stream,
    day_start: UTCDateTime,
    row_counts: float | None = None,
    row_minutes: int = 60,
    bins_per_row: int = 1800,
    clip_rows: float = 0.5,
    title: str | None = None,
) -> None:
    """Draw a 24-hour helicorder of an already preprocessed ``stream``.

    ``row_counts`` is the amplitude shown as one row spacing (see
    :func:`counts_per_row`); traces are clipped at ``clip_rows`` so that
    neighbouring rows never overlap.
    """
    if not stream:
        raise ValueError("Empty stream")
    sr = stream[0].stats.sampling_rate
    row_seconds = row_minutes * 60
    n_rows = int(86400 // row_seconds)
    if row_counts is None:
        row_counts = counts_per_row([stream])

    rows = day_matrix(stream, day_start, sr, row_seconds, n_rows) / row_counts
    lo, hi = envelope(rows, bins_per_row)
    lo, hi = np.clip(lo, -clip_rows, clip_rows), np.clip(hi, -clip_rows, clip_rows)

    x = np.linspace(0, row_minutes, bins_per_row)
    for i in range(n_rows):
        ax.fill_between(x, -i + lo[i], -i + hi[i], color=ROW_COLORS[i % len(ROW_COLORS)],
                        linewidth=0.4, step="mid")

    ax.set_xlim(0, row_minutes)
    ax.set_ylim(-n_rows + 0.3, 0.7)
    ax.set_yticks(-np.arange(n_rows))
    ax.set_yticklabels([(day_start + i * row_seconds).strftime("%H:%M") for i in range(n_rows)],
                       fontsize=7)
    ax.set_xlabel("Minutes past the hour")
    ax.set_ylabel("Hour (UTC)")
    ax.grid(axis="x", color="0.85", linewidth=0.6)
    ax.set_axisbelow(True)
    if title:
        ax.set_title(title, loc="left", fontsize=11, fontweight="bold")
