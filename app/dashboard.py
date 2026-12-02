"""Blue Vector — Interactive Maritime Disruption Intelligence.

Architecture
------------
* ``app/globe_template.py`` holds one self-contained deck.gl page. It is served
  through ``st.iframe`` so the map, the panels and their JavaScript all live
  in the same document.
* Route geometry comes from ``searoute`` (computed once per edge and cached).
  Connectors are drawn as straight lines: they are port-to-junction stubs of a
  few nautical miles, so running a global sea router on them costs time and
  can produce nonsense arcs.
* Every interaction (remove edge, model toggle, disruption mode) sets a query parameter
  and lets Streamlit rerun, so the solver state always matches the map.

Run:
    .venv/bin/python -m streamlit run app/dashboard.py
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys

import pandas as pd
import streamlit as st

# ---------------------------------------------------------------------------
# Path setup
# ---------------------------------------------------------------------------
ROOT = (
    Path(__file__).resolve().parents[1]
    if (Path(__file__).resolve().parents[1] / "config").exists()
    else Path.cwd()
)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.globe_template import render_globe_html  # noqa: E402

CONFIG_DIR    = ROOT / "config"
PROCESSED_DIR = ROOT / "data" / "processed"
INTERIM_DIR   = ROOT / "data" / "interim"

# ---------------------------------------------------------------------------
# Page config — no sidebar chrome, full-bleed
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Blue Vector | Maritime Disruption Intelligence",
    page_icon="🌐",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Strip every pixel of Streamlit chrome.
# MUST use st.markdown(unsafe_allow_html=True) — st.html() creates its own
# sandboxed micro-iframe so CSS doesn't reach the main page.
st.markdown(
    """
    <style>
    #MainMenu, header, footer { display: none !important; }
    .stApp > header { display: none !important; }
    .stApp { background: #020817 !important; }
    .block-container {
        padding: 0 !important;
        max-width: 100vw !important;
        margin: 0 !important;
    }
    section[data-testid="stMain"] > div:first-child {
        padding: 0 !important;
    }
    /* Any residual vertical padding becomes a visible band above/below the
       globe, because the component iframe is stretched to the viewport. */
    [data-testid="stMain"], [data-testid="stMainBlockContainer"],
    [data-testid="stVerticalBlock"], [data-testid="stElementContainer"] {
        padding: 0 !important; margin: 0 !important; gap: 0 !important;
    }
    iframe { display: block !important; border: none !important; }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Antimeridian split
# ---------------------------------------------------------------------------
def split_antimeridian(coords: list) -> list:
    if not coords or len(coords) < 2:
        return []
    segments: list = []
    cur = [[float(coords[0][0]), float(coords[0][1])]]
    for i in range(1, len(coords)):
        lon1 = float(coords[i - 1][0]); lat1 = float(coords[i - 1][1])
        lon2 = float(coords[i][0]);     lat2 = float(coords[i][1])
        if abs(lon1 - lon2) <= 180.0:
            cur.append([lon2, lat2])
        else:
            if lon1 > 0 and lon2 < 0:
                d1 = 180.0 - lon1; d2 = lon2 + 180.0
                lm = round(lat1 + (lat2 - lat1) * (d1 / max(d1 + d2, 1e-6)), 4)
                cur.append([180.0, lm])
                if len(cur) >= 2: segments.append(cur)
                cur = [[-180.0, lm], [lon2, lat2]]
            else:
                d1 = lon1 + 180.0; d2 = 180.0 - lon2
                lm = round(lat1 + (lat2 - lat1) * (d1 / max(d1 + d2, 1e-6)), 4)
                cur.append([-180.0, lm])
                if len(cur) >= 2: segments.append(cur)
                cur = [[180.0, lm], [lon2, lat2]]
    if len(cur) >= 2:
        segments.append(cur)
    return segments


# ---------------------------------------------------------------------------
# Traffic-density basemap
# ---------------------------------------------------------------------------
# Commercial-traffic density, 2008 (NCEAS/NOAA), from the ArcGIS tiled copy of the
# layer. It is a five-class rainbow on a transparent ocean; the classes are
# substituted for the dashboard's blue ramp so the density reads as a basemap and
# the modelled edges stay the brightest thing on the map. The tiles are stitched
# once into a single image because deck.gl's TileLayer mis-scales its bitmaps past
# the world view on this build, and the map is read at whole-world scale anyway.
DENSITY_TILE_URL = (
    "https://tiles.arcgis.com/tiles/nzS0F0zdNLvs7nc8/arcgis/rest/services/"
    "shipping_2008_bilinear_interpolation/MapServer/tile/{z}/{y}/{x}"
)
DENSITY_ZOOM = 3          # 8x8 tiles: about 20 km per pixel
DENSITY_RAMP = {
    (38, 24, 122):  (34, 66, 108, 165),
    (30, 126, 121): (48, 96, 146, 180),
    (47, 172, 101): (66, 136, 186, 190),
    (125, 209, 53): (100, 182, 220, 200),
    (252, 228, 29): (156, 224, 248, 210),
}
DENSITY_CACHE = INTERIM_DIR / f"shipping_density_basemap_z{DENSITY_ZOOM}.png"


def _build_density_basemap() -> bytes:
    """Stitch the density tiles into one recoloured, transparent PNG."""
    import io
    from concurrent.futures import ThreadPoolExecutor
    import urllib.request

    import numpy as np
    from PIL import Image

    n = 2 ** DENSITY_ZOOM
    size = n * 256
    mosaic = np.zeros((size, size, 4), dtype=np.uint8)

    def fetch(xy: tuple[int, int]) -> tuple[int, int, "np.ndarray"]:
        x, y = xy
        url = DENSITY_TILE_URL.format(z=DENSITY_ZOOM, x=x, y=y)
        with urllib.request.urlopen(url, timeout=60) as response:
            return x, y, np.asarray(Image.open(io.BytesIO(response.read())).convert("RGBA"))

    with ThreadPoolExecutor(max_workers=16) as pool:
        tiles = pool.map(fetch, [(x, y) for x in range(n) for y in range(n)])
        for x, y, pixels in tiles:
            mosaic[y * 256:(y + 1) * 256, x * 256:(x + 1) * 256] = pixels

    out = np.zeros_like(mosaic)
    for rgb, colour in DENSITY_RAMP.items():
        mask = ((mosaic[..., 0] == rgb[0]) & (mosaic[..., 1] == rgb[1])
                & (mosaic[..., 2] == rgb[2]))
        out[mask] = colour

    # The raster is drawn as hairlines: scaled down to dashboard size they alias
    # away to nothing. Dilating the alpha by one pixel keeps each track visible
    # without inventing traffic where the source has none.
    alpha = out[..., 3].copy()
    dilated = alpha.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            dilated = np.maximum(dilated, np.roll(np.roll(alpha, dy, 0), dx, 1))
    out[..., 3] = dilated

    buffer = io.BytesIO()
    Image.fromarray(out, "RGBA").save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


@st.cache_data(show_spinner=False)
def load_density_basemap() -> str:
    """Data URI of the recoloured density raster, or "" if it cannot be built."""
    import base64

    try:
        if DENSITY_CACHE.exists():
            png = DENSITY_CACHE.read_bytes()
        else:
            png = _build_density_basemap()
            DENSITY_CACHE.parent.mkdir(parents=True, exist_ok=True)
            DENSITY_CACHE.write_bytes(png)
    except Exception:  # noqa: BLE001 - a basemap must never stop the map from drawing
        return ""
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------
def _rounded_route(coords, passes=6):
    """Round searoute's grid vertices so an edge draws as a curve, not a staircase.

    Lanes get this from scripts/graph/build_lane_geometry.py; chokepoints and connectors are
    routed live, so they take the same helper here. Points closer than 5 km are dropped, which
    is what removes the little hooks a live route leaves at its ends.
    """
    try:
        import numpy as np
        from scripts.graph.build_lane_geometry import simplify, smooth_path

        if len(coords) < 5:
            return coords
        lat = np.array([c[1] for c in coords], dtype=float)
        lon = np.array([c[0] for c in coords], dtype=float)
        s_lat, s_lon = smooth_path(lat, lon, passes)
        return simplify(s_lat, s_lon, every=1, min_km=5.0)
    except Exception:  # a missing raster/routing dep must not stop the map loading
        return coords


@st.cache_data(show_spinner="Loading maritime network…")
def load_network() -> tuple[pd.DataFrame, pd.DataFrame]:
    nodes = pd.read_csv(CONFIG_DIR / "nodes.csv")
    edges = pd.read_csv(CONFIG_DIR / "edges.csv")

    sr_mod = None
    try:
        import searoute as sr
        sr_mod = sr
    except ImportError:
        pass

    # Band-snapped lane geometry wins over a fresh searoute: scripts/graph/build_lane_geometry.py
    # slides each lane onto the corridor the AIS raster lights, which is what the map should show.
    band_path = CONFIG_DIR / "lane_geometry.json"
    band_geometry = json.loads(band_path.read_text()) if band_path.exists() else {}

    segs_list = []
    for row in edges.itertuples():
        segs = None
        if row.edge_id in band_geometry:
            segs = split_antimeridian(band_geometry[row.edge_id])
        # Every edge follows searoute's own sea lanes, connectors included: drawing a
        # port-to-junction link as a straight chord put 25 of the 200 connectors off real
        # traffic (worst 17 % of the line supported, against 99-100 % when routed), and a
        # route costs about a millisecond once the router's graphs are built.
        # append_orig_dest keeps each node's real coordinate as the first and last point, so
        # the line starts and ends at the port/junction and follows the lanes in between
        # instead of stopping at the network point searoute snapped it to.
        if not segs and sr_mod is not None:
            try:
                feat = sr_mod.searoute(
                    [float(row.from_lon), float(row.from_lat)],
                    [float(row.to_lon),   float(row.to_lat)],
                    units="naut", restrictions=["northwest"], append_orig_dest=True,
                )
                segs = split_antimeridian(_rounded_route(feat["geometry"]["coordinates"]))
            except Exception as exc:  # last resort only; all 279 edges route today
                print(f"route_segments: {row.edge_id} not routed ({exc}); drawn straight",
                      file=sys.stderr)
                segs = None
        if not segs:
            segs = split_antimeridian(
                [[float(row.from_lon), float(row.from_lat)],
                 [float(row.to_lon),   float(row.to_lat)]]
            )
        segs_list.append(segs)

    edges["route_segments"] = segs_list
    return nodes, edges


@st.cache_data(show_spinner="Running flow scenario…")
def run_flow_scenario(throttles_json: str, alpha: float, beta: float) -> tuple[str, str]:
    from scripts.flow_model.scenario_engine import run_scenario
    df, summary = run_scenario(
        throttles=json.loads(throttles_json),
        scenario_id="live_dashboard",
        params_override={"alpha": alpha, "beta": beta},
        save_files=False,
    )
    return df.to_json(orient="records"), json.dumps(summary)


@st.cache_data(show_spinner="Loading GNN predictions…")
def load_gnn_predictions(scenario_key: str) -> pd.DataFrame | None:
    """GNN edge predictions for one scenario, or None when none are on disk.

    ``gnn_edge_predictions.parquet`` is written by ``scripts/gnn/evaluate_gnn.py``
    (seed-averaged scenario predictions on the shared edge schema). Older
    ``gnn_simulated_scenarios.parquet`` files hold the *solver targets* the GNN
    imitates, not its predictions, so they are not accepted here.
    """
    path = PROCESSED_DIR / "gnn_edge_predictions.parquet"
    if not path.exists():
        return None
    try:
        df = pd.read_parquet(path)
    except Exception:
        return None
    if "scenario_id" not in df.columns:
        return None
    sub = df[df["scenario_id"] == scenario_key]
    return sub.reset_index(drop=True) if not sub.empty else None


@st.cache_data(show_spinner=False)
def load_brent_series() -> list | None:
    """Weekly observed Brent: ``[week, price]`` for every EIA week.

    ``scripts/price/brent_model.py`` also writes a one-week-ahead prediction into the
    export, but the dashboard no longer shows it: it has no skill over carrying last
    week's price forward (52-week MAE $5.24 vs $5.22). The model remains a separate
    deliverable; the card is the observation only.
    """
    path = PROCESSED_DIR / "brent_weekly_series.csv"
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path)
    except Exception:
        return None
    if not {"week_ending", "observed"} <= set(df.columns):
        return None
    rows = []
    for r in df.itertuples():
        rows.append([str(r.week_ending)[:10], round(float(r.observed), 2)])
    return rows


@st.cache_data(show_spinner="Loading replay frames…")
def load_weekly_replay() -> tuple[pd.DataFrame, pd.DataFrame] | None:
    """Precomputed weekly/monthly frames from ``build_weekly_replay.py``, or None.

    Cached for the session: the parquet is re-read only when Streamlit's cache is cleared
    or the process restarts, which is what ``--server.runOnSave`` reloads are for.
    """
    flows_path = PROCESSED_DIR / "weekly_replay.parquet"
    kpi_path = PROCESSED_DIR / "weekly_replay_kpis.csv"
    if not (flows_path.exists() and kpi_path.exists()):
        return None
    try:
        return pd.read_parquet(flows_path), pd.read_csv(kpi_path)
    except Exception:
        return None


# A preset's date is the week a reader can check it against: picking that scenario at
# the top of the page moves the replay there. Ever Given and the Red Sea trough are the
# weeks whose measured Suez throughput *is* the crisis; Panama's is the first week the
# drought cut the canal to about 0.7 of its pre-crisis norm (the preset's own 24/36).
SCENARIO_ANCHOR_DATES = {
    # The all-open baseline opens on the first measured replay week.
    "baseline":            "2019-01-11",
    "ever_given_2021":     "2021-03-26",   # Suez at 0.46 of its mean — the blockage week
    "red_sea_2024":        "2024-01-26",   # 19.2 % Suez share, the trough already quoted
    "panama_drought_2023": "2023-11-10",   # 0.71 of its mean, against 24/36 = 0.67
    # Not a preset: the first measured week of the 2026 Hormuz crisis, when transits
    # fall from 44 to 3 a week. The chip seeks history here instead of switching on a
    # separate transfer mode.
    "hormuz_2026":         "2026-03-13",
}

# The window ``build_weekly_replay.py`` measures its throttles against. The continuous
# scale divides by the same baseline, so 1.0 means "this edge's pre-crisis norm".
REPLAY_REF_END = "2023-09-30"


def replay_reference(loaded) -> dict[str, float]:
    """Per-edge mean weekly transits over the pre-crisis window."""
    if not loaded:
        return {}
    flows, _ = loaded
    weekly = flows[(flows["granularity"] == "weekly") & (flows["period"] <= REPLAY_REF_END)]
    means = weekly.groupby("edge_id")["tanker_transits"].mean()
    return {str(e): float(v) for e, v in means.items() if float(v) > 0.0}


def _frame_at_or_before(labels: list[str], date: str) -> int | None:
    """Index of the frame ``date`` falls in (weekly labels are week-ending Fridays)."""
    index = None
    for i, label in enumerate(labels):
        if label > date:
            break
        index = i
    return index


def replay_frames_stamp() -> str:
    """Identity of the replay and measured-gate files, so a refreshed export invalidates."""
    stamp = []
    for name in (
        "weekly_replay.parquet",
        "weekly_replay_kpis.csv",
        "chokepoint_weekly_attributes.parquet",
    ):
        try:
            info = (PROCESSED_DIR / name).stat()
            stamp.append(f"{info.st_mtime_ns}:{info.st_size}")
        except OSError:
            stamp.append("-")
    return "|".join(stamp)


@st.cache_data(show_spinner=False)
def _replay_frames(order: tuple[str, ...], _stamp: str) -> dict:
    """``{weekly|monthly: {labels, kpis, u, t, a}}`` for one row order.

    The frames depend only on the files on disk and on which rows the map draws, never
    on the scenario, so a sidebar or throttle rerun must not re-pivot them. ``_stamp``
    is the cache key that follows a new export, not an input. ``a`` is the measured
    PortWatch gate count in tenths, aligned to the same rows as ``t``; lanes have null
    because only the measured gates have an observation.
    """
    loaded = load_weekly_replay()
    if not loaded:
        return {}
    flows, kpi_df = loaded

    # Measured gate counts, independent of the replay export. A missing or broken file
    # must not cost the map its modeled frames, so every failure degrades to null actuals.
    attrs = None
    attrs_path = PROCESSED_DIR / "chokepoint_weekly_attributes.parquet"
    if attrs_path.exists():
        try:
            attrs = pd.read_parquet(
                attrs_path, columns=["edge_id", "week_ending", "weekly_tanker_transits"]
            )
            attrs["edge_id"] = attrs["edge_id"].astype(str)
            attrs["week_ending"] = pd.to_datetime(attrs["week_ending"], errors="coerce")
            attrs["weekly_tanker_transits"] = pd.to_numeric(
                attrs["weekly_tanker_transits"], errors="coerce"
            )
            attrs = attrs.dropna(subset=["edge_id", "week_ending", "weekly_tanker_transits"])
        except Exception:
            attrs = None

    def actual_matrix(granularity: str):
        """Measured counts by frame period and edge, or None when unavailable."""
        if attrs is None or attrs.empty:
            return None
        if granularity == "monthly":
            grouped = attrs.assign(
                period=attrs["week_ending"].dt.to_period("M").dt.to_timestamp()
            ).groupby(["period", "edge_id"])["weekly_tanker_transits"].mean()
        else:
            grouped = attrs.groupby(["week_ending", "edge_id"])[
                "weekly_tanker_transits"
            ].sum()
        return grouped.unstack("edge_id").reindex(columns=list(order))

    matrices = {g: actual_matrix(g) for g in ("weekly", "monthly")}
    payload: dict = {}
    for granularity in ("weekly", "monthly"):
        frame_flows = flows[flows["granularity"] == granularity]
        frame_kpis = kpi_df[kpi_df["granularity"] == granularity].sort_values("period")
        if frame_flows.empty or frame_kpis.empty:
            continue
        util = frame_flows.pivot(
            index="frame_id", columns="edge_id", values="utilization"
        ).reindex(columns=list(order))
        trans = frame_flows.pivot(
            index="frame_id", columns="edge_id", values="tanker_transits"
        ).reindex(columns=list(order))
        utils, transits, actuals, kpis, labels = [], [], [], [], []
        matrix = matrices.get(granularity)
        for krow in frame_kpis.itertuples():
            if krow.frame_id not in util.index:
                continue
            utils.append([
                int(round(min(max(_num(v), 0.0), 1.0e4) * 10000))
                for v in util.loc[krow.frame_id].to_numpy()
            ])
            transits.append([
                int(round(min(max(_num(v), 0.0), 1.0e4) * 10))
                for v in trans.loc[krow.frame_id].to_numpy()
            ])
            actual_row: list[int | None] = [None] * len(order)
            if matrix is not None:
                try:
                    measured = matrix.loc[pd.Timestamp(str(krow.period))]
                except KeyError:
                    measured = None
                if measured is not None:
                    actual_row = [
                        None if pd.isna(v) else int(round(min(max(float(v), 0.0), 1.0e4) * 10))
                        for v in measured.to_numpy()
                    ]
            actuals.append(actual_row)
            labels.append(str(krow.period))
            kpis.append([
                int(krow.cp_transits), float(krow.rerouted_mbw), float(krow.extra_days),
                float(krow.suez_share_pct), float(krow.barrel_miles_pct),
            ])
        payload[granularity] = {
            "labels": labels, "kpis": kpis, "u": utils, "t": transits, "a": actuals,
        }
    return payload


def build_replay_payload(path_rows: list[dict], loaded) -> dict:
    """Per-frame payload for the globe's player and its colour scale.

    ``u``, ``t`` and ``a`` are one value per drawn row per frame — utilisation in
    hundredths of a percent, modeled and measured transits in tenths — so the popup
    and the ramp read the same frame the map is drawing. ``a`` is null for lanes and
    for a frame with no measured gate observation. Rows, not edges: a lane split at
    the antimeridian draws twice and both halves must carry the edge's value, and the
    map build re-sorts ``PATHS``, so a value's position is the row's ``ri``, not its
    array index. ``kpis`` is [crossings, rerouted mb/week, extra days, Suez share,
    barrel-mile change]; ``anchors`` maps a preset to the frame at its own date.
    """
    if not loaded or not path_rows:
        return {}
    order = tuple(str(r["edge_id"]) for r in sorted(path_rows, key=lambda r: r["ri"]))
    # A fresh dict each run, so the anchors below never write into the cached frames.
    payload = dict(_replay_frames(order, replay_frames_stamp()))

    anchors: dict[str, dict[str, int]] = {}
    for key, date in SCENARIO_ANCHOR_DATES.items():
        per_granularity: dict[str, int] = {}
        for granularity in ("weekly", "monthly"):
            labels = payload.get(granularity, {}).get("labels") or []
            index = _frame_at_or_before(labels, date) if labels else None
            if index is not None:
                per_granularity[granularity] = index
        if per_granularity:
            anchors[key] = per_granularity
    if anchors:
        payload["anchors"] = anchors
    return payload


# The frames are large and change only when the export does. Inlined they ride inside the
# iframe document, which Streamlit resends in full on every rerun — so a sidebar nudge ships
# them again. Published as one file under ``app/static/`` they are fetched once and then
# revalidated, and the rerun carries only the page.
REPLAY_STATIC_DIR = Path(__file__).resolve().parent / "static"


@st.cache_data(show_spinner=False)
def _write_replay_asset(blob: str, name: str) -> None:
    REPLAY_STATIC_DIR.mkdir(parents=True, exist_ok=True)
    (REPLAY_STATIC_DIR / name).write_text(blob, encoding="utf-8")


def replay_asset_url(payload: dict) -> str:
    """URL of the frames as a cacheable static file, or "" to inline them in the page.

    The file name carries a digest of its contents, so a new export gets a new URL and a
    cached copy of an old one can never answer for it. Needs ``server.enableStaticServing``
    (set in ``.streamlit/config.toml``); without it the frames go into the document as
    before, so the dashboard still works where that option is off.
    """
    if not payload or not st.config.get_option("server.enableStaticServing"):
        return ""
    blob = json.dumps(payload, separators=(",", ":"))
    name = f"weekly_replay.{hashlib.sha1(blob.encode('utf-8')).hexdigest()[:12]}.json"
    _write_replay_asset(blob, name)
    for stale in REPLAY_STATIC_DIR.glob("weekly_replay.*.json"):
        if stale.name != name:
            try:
                stale.unlink()
            except OSError:
                pass
    # Relative to the app's own root, so it resolves under a baseUrlPath too.
    return f"app/static/{name}"


# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------
# Diagnostic overlay: paints lanes, chokepoints and junctions that carry no traffic in the baseline
# run purple. Switched off now that the dead edges have been reviewed and kept; set it back to True
# to re-inspect (DEAD_COLOR, dead_graph_marks and the legend row below all follow this flag).
MARK_DEAD_TRAFFIC = False
QUIET_TRANSITS = 0.5              # tankers/week on the baseline under which an edge counts as dead
DEAD_COLOR = [168, 85, 247, 235]  # purple, so it cannot be read as a utilisation band


@st.cache_data(show_spinner=False)
def dead_graph_marks() -> tuple[set[str], set[str]]:
    """Baseline-silent edges, and junctions every link of which is silent.

    A lane or chokepoint under ``QUIET_TRANSITS`` tankers a week is drawn but never routed over; a
    junction with no busier link than that is a waypoint holding only those edges together. Both
    are measured on the saved baseline run, so the marking does not move when a scenario is chosen.
    """
    path = PROCESSED_DIR / "baseline_edge_flows.parquet"
    if not path.exists():
        return set(), set()
    flows = pd.read_parquet(path, columns=["scenario_id", "edge_id", "tanker_transits"])
    flows = flows[flows["scenario_id"] == "baseline"]
    transits = {str(e): float(t) for e, t in zip(flows["edge_id"], flows["tanker_transits"].fillna(0.0))}

    edges = pd.read_csv(CONFIG_DIR / "edges.csv")
    dead_edges = {
        str(r.edge_id) for r in edges.itertuples()
        if str(r.edge_type) in ("lane", "chokepoint")
        and transits.get(str(r.edge_id), 0.0) < QUIET_TRANSITS
    }
    on_live_edge = set()
    for r in edges.itertuples():
        if str(r.edge_id) not in dead_edges:
            on_live_edge.update((str(r.from_node), str(r.to_node)))
    nodes = pd.read_csv(CONFIG_DIR / "nodes.csv")
    dead_junctions = {
        str(r.node_id) for r in nodes.itertuples()
        if str(r.node_id).startswith("J_") and str(r.node_id) not in on_live_edge
    }
    return dead_edges, dead_junctions


def util_to_color(util: float, edge_type: str, throttle_factor: float) -> list[int]:
    """Edge colour for a utilisation, on the bands LEGEND_ITEMS advertises.

    Red means *congested* (>95% of capacity), not shut: a closed edge reads as
    the legend's grey "Closed / Removed" swatch, so the two are never confused.
    """
    if throttle_factor < 0.01:
        return [60, 60, 80, 90]
    u = min(max(float(util), 0.0), 1.5)
    if edge_type == "chokepoint":
        if u > 0.95: return [239, 68,  68,  255]
        if u > 0.70: return [249, 115, 22,  240]
        if u > 0.40: return [250, 204, 21,  220]
        return [56, 189, 248, 230]
    elif edge_type == "lane":
        if u > 0.95: return [239, 68,  68,  210]
        if u > 0.70: return [249, 115, 22,  200]
        if u > 0.40: return [250, 204, 21,  185]
        return [56, 189, 248, 170]
    return [100, 180, 255, 100]


def util_to_width(util: float, edge_type: str) -> float:
    u = min(max(float(util), 0.0), 1.5)
    if edge_type == "chokepoint": return max(5.0, min(9.0, 5.0 + u * 4.0))
    if edge_type == "lane":       return max(1.5, min(4.5, 1.5 + u * 3.0))
    return 0.8


# ---------------------------------------------------------------------------
# Build globe layer data
# ---------------------------------------------------------------------------
def _num(value, default: float = 0.0) -> float:
    """Coerce a left-join result to a float. An edge that has no row in the scenario table
    merges in as NaN, and NaN is truthy, so ``float(v or 0.0)`` would pass it straight on."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return default if pd.isna(out) else out


def build_layer_data(
    edges_base:    pd.DataFrame,
    scen_df:       pd.DataFrame,
    gnn_df:        pd.DataFrame | None,
    use_gnn:       bool,
    removed_edges: list[str],
    nodes_df:      pd.DataFrame,
    throttles:     dict | None = None,
) -> tuple[list[dict], list[dict], list[dict]]:

    geo_cols = [c for c in
                ["edge_id", "route_segments", "from_lat", "from_lon", "to_lat", "to_lon"]
                if c in edges_base.columns]
    geo = edges_base[geo_cols].copy()

    src = gnn_df if (use_gnn and gnn_df is not None) else scen_df
    metric_cols = [
        "edge_id", "edge_type", "searoute_passage",
        "oil_volume_bbl", "tanker_transits", "utilization", "delay_days",
        "throttle_factor", "length_nm", "delta_volume_bbl", "anomaly_z", "cost_per_barrel",
    ]
    avail  = [c for c in metric_cols if c in src.columns]
    merged = geo.merge(src[avail], on="edge_id", how="left")

    dead_edges, dead_junctions = dead_graph_marks() if MARK_DEAD_TRAFFIC else (set(), set())

    path_rows: list[dict] = []
    for row in merged.itertuples():
        eid        = str(row.edge_id)
        is_removed = eid in removed_edges
        util       = _num(getattr(row, "utilization",     0.0))
        e_type     = str(getattr(row,  "edge_type",        "lane") or "lane")
        passage    = str(getattr(row,  "searoute_passage", "") or "")
        if passage == "nan": passage = ""
        transits   = round(_num(getattr(row, "tanker_transits",  0.0)), 1)
        delay      = round(_num(getattr(row, "delay_days",       0.0)), 2)
        throttle   = _num(getattr(row,  "throttle_factor",  1.0), 1.0)
        # The scenario throttle is what the user asked for; throttle_factor is the
        # capacity/proxy ratio the solver stores, which is a different number.
        throughput = float((throttles or {}).get(eid, (throttles or {}).get(passage, 1.0)))
        volume     = round(_num(getattr(row, "oil_volume_bbl",   0.0)) / 1e6, 2)
        length     = round(_num(getattr(row, "length_nm",        0.0)), 0)
        cost       = round(_num(getattr(row, "cost_per_barrel",  0.0)), 2)
        anomaly    = round(_num(getattr(row, "anomaly_z",        0.0)), 2)

        color = [60, 60, 80, 90]              if is_removed else util_to_color(util, e_type, throttle)
        width = 1.0                           if is_removed else util_to_width(util, e_type)
        if MARK_DEAD_TRAFFIC and eid in dead_edges:
            color = DEAD_COLOR
            width = max(width, 2.5)

        segs = getattr(row, "route_segments", None)
        if segs is None or (isinstance(segs, float) and pd.isna(segs)):
            segs = [[[float(row.from_lon), float(row.from_lat)],
                     [float(row.to_lon),   float(row.to_lat)]]]
        for seg in segs:
            path_rows.append({
                "edge_id":    eid, "edge_type":  e_type, "passage": passage,
                # Row index in this list. The map build re-sorts PATHS for draw order
                # (connectors, lanes, chokepoints), so a replay frame's band string
                # cannot be indexed by array position — it is indexed by this.
                "ri":         len(path_rows),
                "path":       seg, "color":      color,  "width":   width,
                "util_pct":   round(util * 100, 1),
                "transits":   transits, "delay_days": delay,
                "throttle":   round(throttle, 2),
                "throughput_pct": round(throughput * 100),
                "volume_mbd": volume,  "length_nm":  int(length),
                "cost_per_bbl": cost,  "anomaly_z":  anomaly,
                "is_removed": is_removed,
            })

    port_rows = [
        {"node_id":   str(r.node_id),
         "name":      str(getattr(r, "name",      r.node_id) or r.node_id),
         "node_type": "port",
         "lat": float(r.lat), "lon": float(r.lon),
         "country": str(getattr(r, "country", "") or "")}
        for r in nodes_df[nodes_df["node_type"] == "port"].itertuples()
    ]
    junction_rows = [
        {"node_id":   str(r.node_id),
         "name":      str(getattr(r, "name",      r.node_id) or r.node_id),
         "node_type": str(getattr(r, "node_type", "junction") or "junction"),
         "lat": float(r.lat), "lon": float(r.lon),
         "country": str(getattr(r, "country", "") or ""),
         # temporary: a waypoint no busy lane touches (see dead_graph_marks)
         "dead":      bool(MARK_DEAD_TRAFFIC and str(r.node_id) in dead_junctions)}
        for r in nodes_df[nodes_df["node_type"] != "port"].itertuples()
    ]
    return path_rows, port_rows, junction_rows


def closed_edge_ids(edges: pd.DataFrame, throttles: dict) -> list[str]:
    """Edges whose effective throttle is zero — the solver drops them from the graph."""
    closed: list[str] = []
    for row in edges.itertuples():
        eid     = str(row.edge_id)
        passage = str(getattr(row, "searoute_passage", "") or "")
        if passage == "nan":
            passage = ""
        if float(throttles.get(eid, throttles.get(passage, 1.0))) <= 0.0:
            closed.append(eid)
    return closed


# ---------------------------------------------------------------------------
# KPI helpers
# ---------------------------------------------------------------------------
def compute_kpis(scen_df: pd.DataFrame, summary: dict) -> dict:
    # Rerouted flow is added corridor volume, and the solver already works in barrels per
    # week, so the card reads that weekly total instead of a per-day rate derived from it.
    rerouted_mbw = 0.0
    if "delta_volume_bbl" in scen_df.columns:
        rerouted_mbw = float(
            scen_df.loc[scen_df["delta_volume_bbl"] > 0, "delta_volume_bbl"].sum() / 1e6
        )
    cp_transits  = 0.0
    if "tanker_transits" in scen_df.columns and "edge_type" in scen_df.columns:
        cp_transits = float(
            scen_df.loc[scen_df["edge_type"] == "chokepoint", "tanker_transits"].sum()
        )
    extra_days   = float(summary.get("extra_voyage_days", 0.0))
    suez_share   = float(summary.get("suez_tanker_share", 0.0)) * 100.0
    return {
        "cp_transits":    int(round(cp_transits)),
        "rerouted_mbw":   round(rerouted_mbw, 1),
        "extra_days":     round(extra_days,   1),
        "suez_share_pct": round(suez_share,   1),
    }


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
SCENARIO_LABEL_MAP = {
    "Pre-Crisis Baseline (All Open)":          "baseline",
    "2023–24 Red Sea / Houthi Crisis":         "red_sea_2024",
    "2021 Ever Given Suez Blockage":           "ever_given_2021",
    "2023–24 Panama Canal Drought":            "panama_drought_2023",
    "Hypothetical Strait of Hormuz Closure":   "hormuz_closure",
    "Compound Middle East + Malacca Shock":    "compound_shock",
}

# Sliders step by 0.05, so scenario throughputs are snapped onto that grid.
SLIDER_STEP = 0.05


def snap_step(value: float) -> float:
    return round(round(float(value) / SLIDER_STEP) * SLIDER_STEP, 2)


def preset_throttles(params: dict) -> dict[str, dict]:
    """Scenario presets, taken from the same parameters the flow model was calibrated with."""
    red_sea = snap_step(params.get("red_sea_throttle", 0.65))
    return {
        "Pre-Crisis Baseline (All Open)":          {},
        "2023–24 Red Sea / Houthi Crisis":         {"suez": red_sea, "babalmandab": red_sea},
        "2021 Ever Given Suez Blockage":           {"suez": snap_step(1.0 / 7.0)},
        "2023–24 Panama Canal Drought":            {"panama": snap_step(24.0 / 36.0)},
        "Hypothetical Strait of Hormuz Closure":   {"ormuz": 0.0},
        "Compound Middle East + Malacca Shock":    {"suez": 0.30, "babalmandab": 0.30, "malacca": 0.50},
    }


CHOKEPOINTS = [
    ("suez",         "Suez Canal"),
    ("babalmandab",  "Bab-el-Mandeb"),
    ("ormuz",        "Strait of Hormuz"),
    ("malacca",      "Strait of Malacca"),
    ("panama",       "Panama Canal"),
    ("chili",        "Strait of Magellan"),
    ("south_africa", "Cape of Good Hope"),
    ("bosporus",     "Bosporus"),
    ("gibraltar",    "Strait of Gibraltar"),
    ("sunda",        "Sunda Strait"),
]

CHOKEPOINT_KEYS = {key for key, _ in CHOKEPOINTS}

# Query-param actions carry scenario ids; the sidebar works in display labels.
KEY_TO_LABEL = {key: label for label, key in SCENARIO_LABEL_MAP.items()}

LEGEND_ITEMS = [
    ("Low utilisation (<40%)",       "#38bdf8"),
    ("Moderate (40–70%)",            "#facc15"),
    ("High (70–95%)",                "#f97316"),
    ("Congested / Throttled (>95%)", "#ef4444"),
    ("Closed / Removed",             "#3c3c50"),
]

# Continuous ramp for the "flow vs mean" scale, at ratio 0 / 0.5 / 1 / 1.5 / 2. Blue is
# well below the edge's own norm, red is twice it. globe_template.py draws the same stops.
FLOW_RAMP = [(0.0, "#1d4ed8"), (0.5, "#38bdf8"), (1.0, "#facc15"),
             (1.5, "#f97316"), (2.0, "#ef4444")]


def legend_html() -> str:
    items = list(LEGEND_ITEMS)
    if MARK_DEAD_TRAFFIC:
        items.append(("No traffic in baseline (temp)", "#a855f7"))
    return "".join(
        f'<div style="display:flex;align-items:center;gap:8px;margin-bottom:5px">'
        f'<div style="width:28px;height:3px;border-radius:2px;background:{c}"></div>'
        f'<span style="font-size:11px;color:#94a3b8">{label}</span></div>'
        for label, c in items
    )


def flow_legend_html() -> str:
    """Colour key for the continuous scale: transits ÷ the edge's own pre-crisis mean.

    A lane's utilisation peaks at 0.012, so it never leaves the band legend's first
    colour; this scale is the one reading on which a lane visibly moves.
    """
    stops = ", ".join(f"{c} {ratio / 2.0 * 100:.0f}%" for ratio, c in FLOW_RAMP)
    ticks = "".join(
        f'<span>{ratio:g}×{"+" if ratio == 2.0 else ""}</span>' for ratio, _ in FLOW_RAMP
    )
    return (
        f'<div style="height:8px;border-radius:4px;'
        f'background:linear-gradient(90deg,{stops})"></div>'
        f'<div style="display:flex;justify-content:space-between;font-size:8.5px;'
        f'color:#64748b;font-variant-numeric:tabular-nums;margin-top:3px">{ticks}</div>'
        f'<div style="font-size:8.5px;color:#475569;line-height:1.45;margin-top:5px">'
        f'Transits ÷ that edge\'s own 2019–23 weekly mean. One scale for every edge, '
        f'so a lane moving a few tankers a week is visible.</div>'
    )


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
def init_state(params: dict) -> None:
    for k, v in {
        "removed_edges": [],
        # Per-edge throttle overrides from the globe popup, keyed by edge_id.
        "edge_throttles": {},
        "model_mode":    "flow",
        "scenario":      "Pre-Crisis Baseline (All Open)",
        # Which input the flow model solves: the calibrated presets, or the reader's own
        # chokepoint throttles on the all-open baseline.
        "sim_mode":      "presets",
        "custom_throttles": {key: 1.0 for key, _ in CHOKEPOINTS},
        # Calibrated values from config/flow_params.json, not ad-hoc defaults.
        "alpha":         float(params.get("alpha", 0.12)),
        "beta":          float(params.get("beta", 3.0)),
    }.items():
        if k not in st.session_state:
            st.session_state[k] = v


def parse_chokepoint_throttles(raw: str) -> dict[str, float]:
    """``suez:0.5,ormuz:0`` → a full throttle map; gates not listed stay open."""
    out = {key: 1.0 for key, _ in CHOKEPOINTS}
    for part in raw.split(","):
        key, _, value = part.partition(":")
        if key in out:
            try:
                out[key] = min(max(float(value), 0.0), 1.0)
            except ValueError:
                continue
    return out


def custom_controls_html(values: dict[str, float]) -> str:
    """One slider per gate for the globe's custom-disruption panel."""
    rows = []
    for key, label in CHOKEPOINTS:
        pct = int(round(min(max(float(values.get(key, 1.0)), 0.0), 1.0) * 100))
        rows.append(
            f'<div class="bv-cust-row">'
            f'<div class="bv-cust-head"><span>{label}</span>'
            f'<b class="bv-cust-val" id="bv-cust-v-{key}">{pct}%</b></div>'
            f'<input type="range" min="0" max="100" step="5" value="{pct}" '
            f'data-key="{key}" aria-label="{label} throughput" '
            f'oninput="bvCustomInput(this)"></div>'
        )
    return "".join(rows)


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
def reset_edge_overrides() -> None:
    """A new scenario starts from its own calibrated presets, not per-edge tweaks."""
    st.session_state.edge_throttles = {}


def scenario_changed() -> None:
    """A new scenario drops its overrides and parks the replay on that scenario's week."""
    reset_edge_overrides()
    st.session_state.replay_seek = SCENARIO_LABEL_MAP.get(st.session_state.scenario, "baseline")


def render_sidebar(params: dict, sim_mode: str) -> dict:
    presets = preset_throttles(params)
    with st.sidebar:
        st.markdown("### ⚓ Blue Vector Controls")
        st.caption("Fine-grained controls — the map overlays are interactive too.")

        if sim_mode == "custom":
            st.caption(
                "Custom disruption mode — set the chokepoint throttles in the map's "
                "left panel, then press **Solve disruption**. Demand is the annual "
                "Comtrade matrix, so this is one static solve, not a week of history."
            )
            # The GNN imitates the calibrated scenarios; there is nothing to imitate here.
            st.radio(
                "Model", ["flow", "gnn"],
                format_func=lambda x: "Flow Model (BPR)" if x == "flow" else "GNN Prediction",
                horizontal=True, key="model_mode", disabled=True,
            )
        else:
            # Keyed so the globe's scenario button can move it: a query-param action
            # writes st.session_state.scenario, and a keyless widget would restore
            # its own remembered value and discard that write.
            scenario = st.selectbox(
                "Scenario", list(presets.keys()), key="scenario",
                on_change=scenario_changed,
            )
            # Keyed for the same reason: the globe's own model toggle writes
            # st.session_state.model_mode and a keyless widget would overwrite it.
            st.radio(
                "Model", ["flow", "gnn"],
                format_func=lambda x: "Flow Model (BPR)" if x == "flow" else "GNN Prediction",
                horizontal=True, key="model_mode",
            )

        st.markdown("#### BPR Parameters")
        st.session_state.alpha = st.slider(
            "Alpha", 0.05, 0.35, float(st.session_state.alpha), 0.01)
        st.session_state.beta = st.slider(
            "Beta",  2.0,  5.0,  float(st.session_state.beta),  0.1)

        if sim_mode == "custom":
            return {}

        st.markdown("#### Chokepoint Throttles")
        throttles: dict = dict(presets.get(scenario, {}))
        with st.form("throttle_form"):
            for key, label in CHOKEPOINTS:
                # Key includes the scenario so a new scenario starts from its own
                # preset. The default reads the key back, because the globe's edge
                # slider can carry a chokepoint throttle into it across a reload.
                state_key = f"th_{scenario}_{key}"
                default = float(st.session_state.get(state_key, throttles.get(key, 1.0)))
                throttles[key] = st.slider(
                    label, 0.0, 1.0, default, SLIDER_STEP, key=state_key)
            if st.form_submit_button("⚡ Apply & Update Map", use_container_width=True):
                # These sliders are the canonical chokepoint control, so applying
                # them supersedes any per-edge override set from the globe.
                st.session_state.edge_throttles = {}

    return throttles


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    # Optional cloud-data gate — skip gracefully in dev (no secrets.toml)
    try:
        from app.cloud_data import FILES, restore_bundle
        try:
            bundle_url = st.secrets.get("DATA_BUNDLE_URL", "")
        except (FileNotFoundError, KeyError):
            bundle_url = ""
        if bundle_url:
            with st.spinner("Loading verified dashboard data…"):
                try:
                    restore_bundle(ROOT, bundle_url,
                                   st.secrets.get("DATA_BUNDLE_SHA256", ""))
                except Exception as exc:
                    st.error(f"Dashboard data could not be verified: {exc}")
                    st.stop()
            if any(not (ROOT / name).is_file() for name in FILES):
                st.error(
                    "Dashboard data not configured. "
                    "Supply DATA_BUNDLE_URL / DATA_BUNDLE_SHA256 in Streamlit Secrets."
                )
                st.stop()
    except ImportError:
        pass

    from scripts.flow_model.flow_solver import load_params
    params = load_params()
    init_state(params)

    # Handle query-param actions (globe buttons → URL nav → Streamlit rerun)
    qp     = st.query_params
    action = qp.get("bv_action", "")
    value  = qp.get("bv_value",  "")
    if action:
        # The reload that carries the action also starts a fresh Streamlit
        # session, so the globe sends the rest of its state (scenario, model,
        # input mode, throttles) with the action and it is restored here first.
        carried_ui = qp.get("bv_ui_mode", "")
        if carried_ui in ("presets", "custom"):
            st.session_state.sim_mode = carried_ui
        carried_custom = qp.get("bv_custom", "")
        if carried_custom:
            st.session_state.custom_throttles = parse_chokepoint_throttles(carried_custom)

        carried_scenario = KEY_TO_LABEL.get(qp.get("bv_scenario", ""))
        if carried_scenario:
            st.session_state.scenario = carried_scenario
        carried_model = qp.get("bv_model", "")
        if carried_model in ("flow", "gnn"):
            st.session_state.model_mode = carried_model
        # Switching scenario restarts from that scenario's calibrated presets, so
        # the previous scenario's throttle values must not follow it.
        switch_scenario = action == "set_scenario" and value in KEY_TO_LABEL
        if switch_scenario:
            # A crisis chip is a calibrated preset, not a custom disruption: leave
            # Custom so the selected scenario's throttles are the ones on screen.
            # The reader's custom values stay in session state for their next visit.
            st.session_state.sim_mode = "presets"
            st.session_state.scenario = KEY_TO_LABEL[value]
            # The reload should land on the week that scenario is calibrated to.
            st.session_state.replay_seek = value
        # The Hormuz chip is a measured-history seek, not a second crisis scenario:
        # clear the calibrated scenario so only the Hormuz week is active. The
        # measured player only exists in Presets, so a Custom visit leaves it too.
        if action == "seek_crisis" and value in SCENARIO_ANCHOR_DATES:
            st.session_state.sim_mode = "presets"
            st.session_state.scenario = "Pre-Crisis Baseline (All Open)"
            st.session_state.replay_seek = value
        st.session_state.edge_throttles = {}
        # Preset slider state only: in custom mode bv_throttles carries the custom solve,
        # which must not leak back into the preset sliders.
        if (not switch_scenario and action != "seek_crisis"
                and st.session_state.sim_mode == "presets"):
            for part in qp.get("bv_throttles", "").split(","):
                key, _, raw = part.partition(":")
                try:
                    frac = min(max(float(raw), 0.0), 1.0)
                except ValueError:
                    continue
                if key in CHOKEPOINT_KEYS:
                    # Chokepoint throttles live in the sidebar slider's state.
                    st.session_state[f"th_{st.session_state.scenario}_{key}"] = frac
                elif key:
                    st.session_state.edge_throttles[key] = frac
        if action == "set_ui_mode" and value in ("presets", "custom"):
            st.session_state.sim_mode = value
            if value == "custom":
                # No GNN prediction exists for a disruption the reader invented.
                st.session_state.model_mode = "flow"
        elif action == "apply_custom":
            st.session_state.custom_throttles = parse_chokepoint_throttles(value)
            st.session_state.sim_mode = "custom"
            st.session_state.model_mode = "flow"
        if action == "set_throttle" and value:
            try:
                frac = float(qp.get("bv_throttle", "1") or 1.0)
            except ValueError:
                frac = 1.0
            st.session_state.edge_throttles[value] = min(max(frac, 0.0), 1.0)
        elif action == "restore_edge" and value:
            # Restore means "open this edge", whatever the scenario preset says.
            st.session_state.edge_throttles[value] = 1.0
        elif action == "clear_removed":
            for eid in [e for e in value.split(",") if e]:
                st.session_state.edge_throttles[eid] = 1.0
        st.query_params.clear()
        st.rerun()

    # Load network
    nodes, edges = load_network()

    sim_mode = st.session_state.sim_mode
    throttles = render_sidebar(params, sim_mode)
    # A preset picked since the last run parks the player on its own week; the flag is
    # consumed here so an unrelated rerun does not pull the scrubber back.
    replay_seek = st.session_state.pop("replay_seek", "")
    # A custom disruption replaces every preset with the panel's own gate throttles; with
    # none set it is the all-open baseline.
    if sim_mode == "custom":
        throttles = dict(st.session_state.custom_throttles)
    # Per-edge overrides from the globe win over the scenario preset: the solver
    # checks the edge_id key before chokepoint_portid and searoute_passage.
    throttles.update(st.session_state.edge_throttles)
    scenario_key = ("custom" if sim_mode == "custom"
                    else SCENARIO_LABEL_MAP.get(st.session_state.scenario, "baseline"))
    # Edges the solver drops from the routing graph (throttle 0) — grey on the
    # map and listed in the panel, exactly like the old removed-edge list.
    closed_edges = closed_edge_ids(edges, throttles)

    # Run flow model
    throttle_active = {k: v for k, v in throttles.items() if v < 1.0}
    try:
        scen_df_json, summary_json = run_flow_scenario(
            json.dumps(throttle_active),
            float(st.session_state.alpha),
            float(st.session_state.beta),
        )
        scen_df = pd.DataFrame(json.loads(scen_df_json))
        summary = json.loads(summary_json)
    except Exception as exc:
        st.error(f"Flow solver error: {exc}")
        st.stop()

    # Merge geometry into scen_df
    geo_cols = [c for c in
                ["edge_id", "route_segments", "from_lat", "from_lon", "to_lat", "to_lon"]
                if c in edges.columns]
    if "edge_id" in scen_df.columns and geo_cols:
        scen_df = scen_df.merge(edges[geo_cols], on="edge_id", how="left")

    # GNN predictions (only the calibrated scenarios are trained and exported)
    model_mode = "flow" if sim_mode == "custom" else st.session_state.model_mode
    gnn_df: pd.DataFrame | None = None
    if model_mode == "gnn":
        gnn_df = load_gnn_predictions(scenario_key)
        if gnn_df is not None and geo_cols and "route_segments" not in gnn_df.columns:
            gnn_df = gnn_df.merge(edges[geo_cols], on="edge_id", how="left")

    use_gnn = model_mode == "gnn" and gnn_df is not None
    gnn_available = sim_mode != "custom" and load_gnn_predictions(scenario_key) is not None

    # Build layer data
    path_rows, port_rows, junction_rows = build_layer_data(
        edges_base    = edges,
        scen_df       = scen_df,
        gnn_df        = gnn_df,
        use_gnn       = use_gnn,
        removed_edges = closed_edges,
        nodes_df      = nodes,
        throttles     = throttles,
    )
    kpis = compute_kpis(scen_df, summary)

    # The continuous scale's denominator: each edge's own pre-crisis weekly mean. It rides
    # on the rows rather than in the frames, because the live solve divides by it too.
    replay_loaded = load_weekly_replay()
    replay_ref = replay_reference(replay_loaded)
    for row in path_rows:
        row["ref"] = round(replay_ref.get(str(row["edge_id"]), 0.0), 2)

    # The frames either ride in the page or are fetched from a file the browser caches.
    replay_payload = build_replay_payload(path_rows, replay_loaded)
    replay_url = replay_asset_url(replay_payload)

    # The flat map is the default. The globe remains available for comparison:
    # set BV_MAP=globe (or 3d) to render the same page in GlobeView.
    view_mode = "globe" if os.environ.get("BV_MAP", "").strip().lower() in {"3d", "globe"} else "map"

    html = render_globe_html(
        paths          = path_rows,
        ports          = port_rows,
        junctions      = junction_rows,
        kpis           = kpis,
        brent_series   = load_brent_series(),
        removed_edges  = closed_edges,
        model_mode     = "gnn" if use_gnn else "flow",
        scenario_key   = scenario_key,
        view_mode      = view_mode,
        throttles      = throttles,
        ui_mode        = sim_mode,
        custom_throttles = dict(st.session_state.custom_throttles),
        custom_rows_html = custom_controls_html(st.session_state.custom_throttles),
        gnn_available  = gnn_available,
        legend_html    = legend_html(),
        legend_flow_html = flow_legend_html(),
        density_basemap = load_density_basemap() if view_mode == "map" else "",
        replay         = replay_payload,
        replay_url     = replay_url,
        replay_seek    = replay_seek,
    )

    # height is a placeholder: the page's own script expands the iframe to the
    # parent viewport once it loads.
    st.iframe(html, height=1000)


if __name__ == "__main__":
    main()
