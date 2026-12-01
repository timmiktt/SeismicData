import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt

from seismic_sep import db, mseed_io
from seismic_sep.dashboard import build_dashboard, metadata_text
from seismic_sep.iris import StationInfo
from seismic_sep.station_map import plot_station_map

# Invented coordinates, for testing only.
STATIONS = [
    StationInfo("CC", "SEP", 46.20, -122.19, 2100.0, "Test site", None, None),
    StationInfo("CC", "SUG", 46.22, -122.18, 1900.0, "Test site 2", None, None),
]


def test_metadata_text_lists_files_and_stations(conn, synthetic_mseed):
    db.load_mseed(conn, mseed_io.read_mseed(synthetic_mseed))
    db.upsert_station_metadata(conn, STATIONS)
    text = metadata_text(conn)
    assert "CC.SEP.--.EHZ" in text and "synthetic.mseed" in text
    assert "STEIM2" in text and "CC.SUG" in text


def test_build_dashboard_writes_png(conn, synthetic_mseed, tmp_path):
    db.load_mseed(conn, mseed_io.read_mseed(synthetic_mseed))
    db.upsert_station_metadata(conn, STATIONS)
    out = tmp_path / "dashboard.png"
    fig = build_dashboard(conn, title="Test", basemap=False, output=out, dpi=40)
    assert out.stat().st_size > 0
    assert len(fig.axes) == 3  # metadata, map, one helicorder (one day of data)
    plt.close(fig)


def test_map_without_coordinates_does_not_fail(conn, synthetic_mseed):
    db.load_mseed(conn, mseed_io.read_mseed(synthetic_mseed))  # no IRIS lookup
    fig, ax = plt.subplots()
    plot_station_map(ax, db.stations(conn), basemap=False)
    plt.close(fig)
