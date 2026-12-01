"""Compare the lanes we draw with real shipping traffic (NOAA/NCEAS Commercial Shipping Lanes).

Run (from anywhere):  python scripts/validation/validate_lane_geometry.py [--refresh]

Reference
---------
NCEAS / NOAA "Commercial Shipping Lanes": 1 km raster of ship-track density built from
1,189,127 GPS fixes reported by 3,374 commercial and research ships, Oct 2004 - Oct 2005
(~11 % of ships at sea). Published by NOAA Science on a Sphere; the tiled ArcGIS copy is
the one sampled here. A cell with data means at least one ship track crossed it; colour
encodes density. The raster is 2004-05, so a lane without support is strong evidence that
we drew it where ships did not go, while support is corroboration rather than proof of
today's routing.

What is checked
---------------
--straight-connectors reproduces the older drawing, where a port-to-junction link was a
straight chord; without it the audit measures what the dashboard renders now (every edge
through searoute, connectors included).

For every edge in config/edges.csv, using exactly the geometry app/dashboard.py renders:
  support_pct    share of sampled points with a reference ship track within SUPPORT_KM
  density        mean reference density along the lane (green channel, 0-255; higher = busier)
  land_run_km    longest continuous stretch over land, in km (the first/last END_KM ignored)
  land_pct       share of sampled points on land, same ends ignored
  max_dev_km     largest distance from a sampled point to the nearest reference track

The land mask is 1 km, so canals, straits and river channels narrower than that read as
land: Panama, Suez, the Bosphorus and the Mississippi ports all show land runs. That is
why the run length is reported -- a canal transit is tens of km, a lane cutting across a
continent would be hundreds.

Output
------
  data/interim/shipping_density_z4.npz   cached reference mosaic (alpha = track present)
  data/interim/lane_geometry_validation.csv   one row per edge, worst support first
  console summary: the lanes that disagree with the reference and every land crossing.

Zoom 4 gives about 10 km per pixel (360 deg / 16 tiles / 256 px). The window is 2 px,
so "supported" means a track within roughly SUPPORT_KM of the drawn line.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config"
CACHE = ROOT / "data/interim/shipping_density_z4.npz"
GEOM_CACHE = ROOT / "data/interim/edge_geometry_searoute.json"
LANE_GEOM = ROOT / "config/lane_geometry.json"   # band-snapped lines the map draws
OUT = ROOT / "data/interim/lane_geometry_validation.csv"

TILE_URL = ("https://tiles.arcgis.com/tiles/nzS0F0zdNLvs7nc8/arcgis/rest/services/"
            "shipping_2008_bilinear_interpolation/MapServer/tile/{z}/{y}/{x}")
ZOOM = 4
WINDOW_PX = 2          # search radius for a reference track, in mosaic pixels
SAMPLE_KM = 10.0       # spacing between sampled points along an edge
END_KM = 40.0          # ignore land at a port/junction end (ports are on land)


# --------------------------------------------------------------------------- reference raster
def _fetch_tile(args: tuple[int, int]) -> tuple[int, int, np.ndarray | None]:
    x, y = args
    url = TILE_URL.format(z=ZOOM, x=x, y=y)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=45) as response:
                image = Image.open(io.BytesIO(response.read())).convert("RGBA")
            return x, y, np.asarray(image)
        except Exception:  # noqa: BLE001 - network flake, retried below
            if attempt == 2:
                return x, y, None
    return x, y, None


def reference_mosaic(refresh: bool = False) -> np.ndarray:
    """Return [alpha, green] mosaics of the shipping-density raster, cached on disk."""
    if CACHE.exists() and not refresh:
        stored = np.load(CACHE)
        return np.dstack([stored["alpha"], stored["green"]])

    n = 2 ** ZOOM
    alpha = np.zeros((n * 256, n * 256), dtype=bool)
    green = np.zeros((n * 256, n * 256), dtype=np.uint8)
    tiles = [(x, y) for x in range(n) for y in range(n)]
    missing = 0
    with ThreadPoolExecutor(max_workers=16) as pool:
        for x, y, pixels in pool.map(_fetch_tile, tiles):
            if pixels is None:
                missing += 1
                continue
            alpha[y * 256:(y + 1) * 256, x * 256:(x + 1) * 256] = pixels[..., 3] > 0
            green[y * 256:(y + 1) * 256, x * 256:(x + 1) * 256] = pixels[..., 1]
    if missing:
        print(f"WARNING: {missing}/{len(tiles)} reference tiles failed to download", file=sys.stderr)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(CACHE, alpha=alpha, green=green)
    return np.dstack([alpha, green])


def lonlat_to_pixel(lat: float, lon: float) -> tuple[int, int]:
    n = 2 ** ZOOM * 256
    x = int((lon + 180.0) / 360.0 * n) % n
    lat = max(min(lat, 85.0), -85.0)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return x, min(max(y, 0), n - 1)


# --------------------------------------------------------------------------- geometry
def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def route_coords(lat1, lon1, lat2, lon2) -> list[list[float]]:
    """Searoute geometry between two ends, straight line when searoute fails."""
    try:
        import searoute as sr
        feature = sr.searoute([lon1, lat1], [lon2, lat2], units="naut",
                              restrictions=["northwest"], append_orig_dest=True)
        coords = feature["geometry"]["coordinates"]
        if coords and len(coords) >= 2:
            return coords
    except Exception:  # noqa: BLE001 - fall back to the straight line the app also falls back to
        pass
    return [[lon1, lat1], [lon2, lat2]]


def geometry_for(edges: pd.DataFrame, refresh: bool = False) -> dict[str, list[list[float]]]:
    # Band-snapped geometry wins when it exists: the audit must measure the line the map
    # draws, not the searoute line it replaced. scripts/graph/build_lane_geometry.py owns it.
    band = json.loads(LANE_GEOM.read_text()) if LANE_GEOM.exists() else {}
    cache: dict[str, list[list[float]]] = {}
    if GEOM_CACHE.exists() and not refresh:
        cache = json.loads(GEOM_CACHE.read_text())
    out = {}
    changed = False
    for row in edges.itertuples():
        # "|lanes" marks geometry built with append_orig_dest, so an older cache rebuilds
        key = f"{row.edge_id}|{row.from_lat:.4f},{row.from_lon:.4f}|{row.to_lat:.4f},{row.to_lon:.4f}|lanes"
        if key not in cache:
            cache[key] = route_coords(float(row.from_lat), float(row.from_lon),
                                      float(row.to_lat), float(row.to_lon))
            changed = True
        out[row.edge_id] = band.get(row.edge_id) or cache[key]
    if changed:
        GEOM_CACHE.parent.mkdir(parents=True, exist_ok=True)
        GEOM_CACHE.write_text(json.dumps(cache))
    return out


def wrap_lon(lon: float) -> float:
    """Normalise a longitude into [-180, 180); searoute returns values at 180."""
    return (lon + 180.0) % 360.0 - 180.0


def densify(coords: list[list[float]], step_km: float) -> list[tuple[float, float]]:
    """Points every step_km along a lon/lat polyline (great-circle interpolation per leg)."""
    pts = []
    for (lon1, lat1), (lon2, lat2) in zip(coords, coords[1:]):
        leg = haversine_km(lat1, lon1, lat2, lon2)
        steps = max(1, int(leg / step_km))
        for i in range(steps):
            f = i / steps
            pts.append((lat1 + (lat2 - lat1) * f, wrap_lon(lon1 + (lon2 - lon1) * f)))
    pts.append((coords[-1][1], wrap_lon(coords[-1][0])))
    return pts


# --------------------------------------------------------------------------- checks
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="re-download the reference mosaic")
    parser.add_argument("--straight-connectors", action="store_true",
                        help="draw connectors as straight chords, as the map used to")
    args = parser.parse_args()

    edges = pd.read_csv(CONFIG / "edges.csv")
    mosaic = reference_mosaic(args.refresh)
    alpha, green = mosaic[..., 0], mosaic[..., 1]
    height, width = alpha.shape

    # land mask: 1 km grid, so treat it as indicative and never fail on a single point
    from global_land_mask import globe

    geometry = geometry_for(edges, args.refresh)
    rows = []
    for row in edges.itertuples():
        coords = geometry[row.edge_id]
        if args.straight_connectors and row.edge_type == "connector":
            coords = [[float(row.from_lon), float(row.from_lat)],
                      [float(row.to_lon), float(row.to_lat)]]
        pts = densify(coords, SAMPLE_KM)
        n = len(pts)
        supported, devs, greens, flags = [], [], [], []
        for i, (lat, lon) in enumerate(pts):
            px, py = lonlat_to_pixel(lat, lon)
            window = alpha[max(py - WINDOW_PX, 0):min(py + WINDOW_PX + 1, height),
                           max(px - WINDOW_PX, 0):min(px + WINDOW_PX + 1, width)]
            supported.append(bool(window.any()))
            greens.append(int(green[py, px]))
            if WINDOW_PX <= px < width - WINDOW_PX and WINDOW_PX <= py < height - WINDOW_PX:
                # distance to the nearest track inside the window (0 when the point itself has one)
                ys, xs = np.nonzero(alpha[py - WINDOW_PX:py + WINDOW_PX + 1,
                                           px - WINDOW_PX:px + WINDOW_PX + 1])
                if len(ys):
                    devs.append(float(np.hypot(ys - WINDOW_PX, xs - WINDOW_PX).min()) * 9.8)
            flags.append(bool(globe.is_land(float(lat), float(lon))))

        land_run = run = 0.0
        for i, flag in enumerate(flags):
            if flag and 2 <= i < n - 2:
                run += SAMPLE_KM
                land_run = max(land_run, run)
            else:
                run = 0.0
        on_land = sum(1 for i, flag in enumerate(flags) if flag and 2 <= i < n - 2)

        rows.append({
            "edge_id": row.edge_id,
            "edge_type": row.edge_type,
            "from_node": row.from_node,
            "to_node": row.to_node,
            "length_nm": row.length_nm,
            "support_pct": round(100.0 * sum(supported) / n, 1),
            "density": round(float(np.mean(greens)), 1),
            "land_pct": round(100.0 * on_land / n, 1),
            "land_run_km": round(land_run),
            "max_dev_km": round(max(devs), 1) if devs else None,
        })

    result = pd.DataFrame(rows).sort_values(["edge_type", "support_pct"])
    result.to_csv(OUT, index=False)

    lanes = result[result.edge_type != "connector"]
    connectors = result[result.edge_type == "connector"]
    print(f"\n{len(result)} edges: {len(lanes)} lanes/chokepoints, {len(connectors)} connectors")
    for label, part in (("lanes + chokepoints", lanes), ("connectors", connectors)):
        print(f"  {label:20} median support {part.support_pct.median():5.1f}%  "
              f"mean {part.support_pct.mean():5.1f}%  below 50%: {(part.support_pct < 50).sum()}")
    print("\nUnsupported lanes (support < 60%):")
    for row in lanes[lanes.support_pct < 60].itertuples():
        print(f"  {row.edge_id} {row.from_node:>22} -> {row.to_node:<22} "
              f"{row.support_pct:5.1f}%  dev {row.max_dev_km} km  land {row.land_pct}%  {row.length_nm:.0f} nm")
    # 20 km is roughly the width of a canal, a river channel or a narrow strait; longer runs
    # over the mask mean the line is over solid ground
    wide = result[result.land_run_km >= 20].sort_values("land_run_km", ascending=False)
    print(f"\nEdges running over land for 20 km or more: {len(wide)}")
    for row in wide.itertuples():
        print(f"  {row.edge_id} {row.from_node:>22} -> {row.to_node:<22} {row.land_run_km:4.0f} km"
              f"  ({row.land_pct:4.1f}% of {row.length_nm:.0f} nm)")
    print(f"\nWrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
