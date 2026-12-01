"""One-page static dashboard: title, metadata panel, station map, helicorders."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec
from obspy import UTCDateTime

from . import db
from .helicorder import counts_per_row, plot_helicorder, preprocess
from .station_map import plot_station_map


def _fmt_ns(ns: int) -> str:
    return UTCDateTime(ns=ns).strftime("%Y-%m-%d %H:%M:%S")


def metadata_text(conn: sqlite3.Connection) -> str:
    """Human-readable summary of the stored miniSEED data, built with SQL."""
    files = db.file_summary(conn)
    src = conn.execute(
        "SELECT DISTINCT encoding, record_length, byte_order FROM source_file"
    ).fetchall()
    lines = ["MINISEED METADATA", ""]

    for ch in db.channels_with_data(conn):
        loc = ch["location"] or "--"
        lines.append(f"Channel     {ch['network']}.{ch['station']}.{loc}.{ch['channel']}")
        lines.append(f"Sample rate {ch['sample_rate_hz']:g} Hz")
    for s in src:
        order = "big-endian" if s["byte_order"] == ">" else "little-endian"
        lines.append(f"Encoding    {s['encoding']}, {s['record_length']}-byte records, {order}")
    lines.append("")

    lines.append(f"{'File':<12}{'Start (UTC)':<21}{'End (UTC)':<21}{'MB':>5}{'Segs':>5}"
                 f"{'Samples':>11}{'Gaps s':>8}{'Cover':>7}{'Q':>3}")
    for f in files:
        span = (f["last_ns"] - f["first_ns"]) / 1e9 + 1 / f["sample_rate_hz"]
        cover = f["samples"] / (span * f["sample_rate_hz"]) * 100
        lines.append(
            f"{f['file_name']:<12}{_fmt_ns(f['first_ns']):<21}{_fmt_ns(f['last_ns']):<21}"
            f"{f['size_bytes'] / 1e6:>5.1f}{f['segments']:>5}{f['samples']:>11,}"
            f"{f['gap_s']:>8.1f}{cover:>6.1f}%{f['quality']:>3}"
        )
    lines.append("Segs = gap-free segments; Gaps s = seconds missing; Cover = share of")
    lines.append("the span with samples; Q = miniSEED data quality flag (D = data)")
    lines.append("")

    lines.append(f"{'Station':<10}{'Lat':>9}{'Lon':>11}{'Elev m':>8}  Site")
    for s in db.stations(conn):
        if s["latitude"] is None:
            lines.append(f"{s['network']}.{s['station']:<7}  (coordinates not retrieved)")
            continue
        lines.append(
            f"{s['network'] + '.' + s['station']:<10}{s['latitude']:>9.4f}{s['longitude']:>11.4f}"
            f"{s['elevation_m']:>8.0f}  {s['site_name'] or ''}"
        )
    return "\n".join(lines)


def build_dashboard(
    conn: sqlite3.Connection,
    title: str = "Seismic Data Overview",
    freqmin: float | None = 0.5,
    basemap: bool = True,
    output: str | Path | None = None,
    dpi: int = 110,
) -> plt.Figure:
    """Compose the dashboard figure from the database and optionally save it.

    ``freqmin`` is the high-pass corner (Hz) applied to the helicorders; ``None``
    disables filtering. All helicorders share one amplitude scale.
    """
    # One helicorder per (channel, UTC day) with data, preprocessed once.
    panels = []
    for ch in db.channels_with_data(conn):
        nslc = (ch["network"], ch["station"], ch["location"], ch["channel"])
        for day in db.days_with_data(conn, *nslc):
            stream = preprocess(db.read_stream(conn, *nslc, day, day + 86400), freqmin)
            panels.append((nslc, day, stream))
    row_counts = counts_per_row(stream for _, _, stream in panels)
    filter_note = f"high-pass {freqmin:g} Hz" if freqmin else "unfiltered"

    height = 6.5 + 7.5 * len(panels)
    fig = plt.figure(figsize=(16, height))
    gs = GridSpec(1 + len(panels), 2, figure=fig, width_ratios=[1.15, 1],
                  height_ratios=[6.5] + [7.5] * len(panels), hspace=0.32, wspace=0.12,
                  top=1 - 1.0 / height, bottom=0.5 / height, left=0.05, right=0.98)
    fig.suptitle(title, fontsize=20, fontweight="bold", y=1 - 0.25 / height)

    ax_meta = fig.add_subplot(gs[0, 0])
    ax_meta.set_axis_off()
    ax_meta.text(0, 1, metadata_text(conn), family="monospace", fontsize=8.6, va="top",
                 transform=ax_meta.transAxes,
                 bbox=dict(boxstyle="round,pad=0.8", fc="#f7f7f7", ec="#bbbbbb"))

    plot_station_map(fig.add_subplot(gs[0, 1]), db.stations(conn), basemap=basemap)

    for i, ((net, sta, loc, cha), day, stream) in enumerate(panels, start=1):
        plot_helicorder(
            fig.add_subplot(gs[i, :]), stream, day, row_counts=row_counts,
            title=f"Helicorder  {net}.{sta}.{loc or '--'}.{cha}  {day.strftime('%Y-%m-%d')} (UTC)"
                  f"   {filter_note}   row spacing = {row_counts:,.0f} counts",
        )

    if output:
        fig.savefig(output, dpi=dpi, bbox_inches="tight")
    return fig
