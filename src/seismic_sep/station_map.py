"""Static station map.

Stations are drawn in Web Mercator (EPSG:3857) so an OpenStreetMap-style
basemap can be added with ``contextily``. If the tiles cannot be downloaded
(for example, no internet access) the map still renders, without the basemap.
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Sequence

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import FuncFormatter
from pyproj import Transformer

log = logging.getLogger(__name__)

_TO_MERC = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
_TO_LONLAT = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)


def plot_station_map(
    ax: plt.Axes,
    stations: Sequence[sqlite3.Row],
    padding_km: float = 4.0,
    basemap: bool = True,
    title: str = "Station locations",
) -> None:
    """Plot stations (rows with network, station, latitude, longitude, has_data)."""
    located = [s for s in stations if s["latitude"] is not None and s["longitude"] is not None]
    if not located:
        ax.text(0.5, 0.5, "No station coordinates available", ha="center", va="center",
                transform=ax.transAxes)
        ax.set_axis_off()
        return

    lon = np.array([s["longitude"] for s in located])
    lat = np.array([s["latitude"] for s in located])
    x, y = _TO_MERC.transform(lon, lat)

    # Mercator stretches distances by 1/cos(latitude); pad in true kilometers.
    pad = padding_km * 1000 / np.cos(np.radians(lat.mean()))
    x0, x1, y0, y1 = x.min() - pad, x.max() + pad, y.min() - pad, y.max() + pad

    # Widen the shorter side so the extent matches the panel's shape. The map then
    # fills the panel at true scale, and the basemap tiles cover all of it.
    fig_w, fig_h = ax.figure.get_size_inches()
    box = ax.get_position()
    panel_ratio = (box.height * fig_h) / (box.width * fig_w)
    cx_, cy_ = (x0 + x1) / 2, (y0 + y1) / 2
    half_w, half_h = (x1 - x0) / 2, (y1 - y0) / 2
    if half_h / half_w < panel_ratio:
        half_h = half_w * panel_ratio
    else:
        half_w = half_h / panel_ratio
    ax.set_xlim(cx_ - half_w, cx_ + half_w)
    ax.set_ylim(cy_ - half_h, cy_ + half_h)
    ax.set_aspect("equal")

    for s, xi, yi in zip(located, x, y):
        recorded = bool(s["has_data"])
        ax.scatter(xi, yi, marker="^", s=220 if recorded else 150,
                   c="#d32f2f" if recorded else "#1565c0",
                   edgecolors="black", linewidths=0.8, zorder=3)
        ax.annotate(f"{s['network']}.{s['station']}", (xi, yi), xytext=(7, 7),
                    textcoords="offset points", fontsize=10, fontweight="bold", zorder=4,
                    bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.8))

    # Empty plots that exist only to create the two legend entries
    ax.scatter([], [], marker="^", s=120, c="#d32f2f", edgecolors="black",
               label="Station in miniSEED data")
    ax.scatter([], [], marker="^", s=90, c="#1565c0", edgecolors="black",
               label="Additional IRIS station")
    ax.legend(loc="lower left", fontsize=8, framealpha=0.9)

    if basemap:
        try:
            import contextily as cx

            cx.add_basemap(ax, crs="EPSG:3857", source=cx.providers.OpenTopoMap,
                           attribution_size=6)
        except Exception as exc:  # network or tile-server problems are non-fatal
            log.warning("Basemap unavailable (%s); drawing map without tiles", exc)
            ax.set_facecolor("#eef3f7")

    # Label the axes in degrees even though the data is in meters.
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{_TO_LONLAT.transform(v, 0)[0]:.2f}°"))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{_TO_LONLAT.transform(0, v)[1]:.2f}°"))
    ax.tick_params(labelsize=8)
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    ax.set_title(title, loc="left", fontsize=11, fontweight="bold")
