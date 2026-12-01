"""Which lit water does the graph not run through?

The lanes are placed against the AIS density raster (z4, 10 km/px). This script
inverts the question: it scans the raster for ocean the survey *lights* and asks
how far it is from the nearest lane, then clusters the far cells into corridors
and ranks them by bright-pixel mass. Those clusters are where a lane is missing
(nothing at all nearby) as opposed to misaligned (a lane a few cells away).

Method
  1 degree cells. A cell is LIT when its mean green >= MEAN_MIN and it holds at
  least BRIGHT_MIN pixels at green >= BRIGHT (a faint smear of single tracks does
  not qualify). A cell is COVERED when a laned path passes through it; paths are
  sampled every ~11 km from data/interim/edge_geometry_searoute.json so a cell is
  covered by any lane that crosses it, not just by its endpoints.
  Coverage distance is the Chebyshev distance in cells to the nearest covered
  cell. Lit cells at distance >= GAP up to MAX_RING are clustered (8-connected)
  and ranked by their summed bright pixel values.

Reading the output
  far = 2-3 usually means a wide band beside a busy lane (a 1 degree cell that
  the lane itself misses by one ring), not a missing route. A cluster with
  far >= 4 and a large mass is a corridor the graph does not have. Check its
  cells against the map before adding anything: a corridor still has to beat the
  lane the graph already uses on mean density, per the rule in OVERVIEW.md 2.5.

Output: data/interim/raster_coverage.csv (one row per cluster) and the top of it
on stdout. No scipy: distances are cell rings, which is all the resolution needs.
"""
from __future__ import annotations

import json
import math
from collections import deque
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DENSITY = ROOT / "data/interim/shipping_density_z4.npz"
EDGES = ROOT / "config/edges.csv"
GEOMETRY = ROOT / "data/interim/edge_geometry_searoute.json"
LANE_GEOMETRY = ROOT / "config/lane_geometry.json"   # band-snapped lines the map draws
OUT = ROOT / "data/interim/raster_coverage.csv"

SIZE = 4096               # raster is SIZE x SIZE (z4, 10 km per pixel at the equator)
MEAN_MIN = 50.0           # mean green a 1 degree cell needs to count as lit
BRIGHT = 100              # green at which a pixel counts as a bright track
BRIGHT_MIN = 25           # bright pixels a lit cell needs
GAP = 2                   # rings between a lit cell and a lane before it is a gap
MAX_RING = 8              # rings searched; beyond this a cell is simply "no lane nearby"
LAT_MIN, LAT_MAX = -84, 84
SAMPLE_DEG = 0.1          # ~11 km between sampled path points


def cell_slice(green: np.ndarray, lat: float, lon: float) -> np.ndarray:
    """Raster pixels inside the 1 degree cell centred on (lat, lon)."""
    y0 = int((1.0 - math.asinh(math.tan(math.radians(lat + 0.5))) / math.pi) / 2 * SIZE)
    y1 = int((1.0 - math.asinh(math.tan(math.radians(lat - 0.5))) / math.pi) / 2 * SIZE)
    x0 = int((lon - 0.5 + 180) / 360 * SIZE)
    x1 = int((lon + 0.5 + 180) / 360 * SIZE)
    return green[max(y0, 0):max(y1, y0 + 1), x0:x1]


def path_points(coords):
    for (x1, y1), (x2, y2) in zip(coords, coords[1:]):
        n = max(1, int(max(abs(x2 - x1), abs(y2 - y1)) / SAMPLE_DEG))
        for k in range(n + 1):
            f = k / n
            yield y1 + (y2 - y1) * f, x1 + (x2 - x1) * f


def coverage_distance(covered: np.ndarray, rings: int) -> np.ndarray:
    """Chebyshev distance in cells from every cell to the nearest covered cell."""
    big = 999
    dist = np.where(covered, 0, big).astype(np.int16)
    for _ in range(rings):
        grown = dist.copy()
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                if di == 0 and dj == 0:
                    continue
                shifted = np.full_like(dist, big)
                src_i = slice(max(di, 0), dist.shape[0] + min(di, 0))
                src_j = slice(max(dj, 0), dist.shape[1] + min(dj, 0))
                dst_i = slice(max(-di, 0), dist.shape[0] + min(-di, 0))
                dst_j = slice(max(-dj, 0), dist.shape[1] + min(-dj, 0))
                shifted[src_i, src_j] = dist[dst_i, dst_j] + 1
                grown = np.minimum(grown, shifted)
        dist = grown
    return dist


def clusters(gap: np.ndarray, mass: np.ndarray, dist: np.ndarray, offset: int) -> pd.DataFrame:
    seen = np.zeros_like(gap)
    rows = []
    for i in range(gap.shape[0]):
        for j in range(gap.shape[1]):
            if not gap[i, j] or seen[i, j]:
                continue
            queue = deque([(i, j)])
            seen[i, j] = True
            cells = []
            while queue:
                ci, cj = queue.popleft()
                cells.append((ci, cj))
                for di in (-1, 0, 1):
                    for dj in (-1, 0, 1):
                        ni, nj = ci + di, cj + dj
                        if (0 <= ni < gap.shape[0] and 0 <= nj < gap.shape[1]
                                and gap[ni, nj] and not seen[ni, nj]):
                            seen[ni, nj] = True
                            queue.append((ni, nj))
            lats = [offset + c[0] + 0.5 for c in cells]
            lons = [c[1] - 180 + 0.5 for c in cells]
            rows.append({
                "cells": len(cells),
                "bright_mass": float(sum(mass[c] for c in cells)),
                "lat_min": min(lats), "lat_max": max(lats),
                "lon_min": min(lons), "lon_max": max(lons),
                "lat_c": float(np.mean(lats)), "lon_c": float(np.mean(lons)),
                "rings_far": int(max(dist[ci, cj] for ci, cj in cells)),
            })
    return pd.DataFrame(rows).sort_values("bright_mass", ascending=False)


def main() -> None:
    green = np.load(DENSITY)["green"].astype(np.float32)
    nlat = LAT_MAX - LAT_MIN
    lit = np.zeros((nlat, 360), dtype=bool)
    mass = np.zeros((nlat, 360), dtype=np.float32)
    for i in range(nlat):
        for j in range(360):
            px = cell_slice(green, LAT_MIN + i + 0.5, -180 + j + 0.5)
            bright = int((px >= BRIGHT).sum())
            if px.size and bright >= BRIGHT_MIN and float(px.mean()) >= MEAN_MIN:
                lit[i, j] = True
                mass[i, j] = float(px[px >= BRIGHT].sum())

    edges = pd.read_csv(EDGES)
    geometry = json.loads(GEOMETRY.read_text()) if GEOMETRY.exists() else {}
    band = json.loads(LANE_GEOMETRY.read_text()) if LANE_GEOMETRY.exists() else {}
    covered = np.zeros_like(lit)
    for e in edges[edges.edge_type == "lane"].itertuples():
        key = f"{e.edge_id}|{e.from_lat:.4f},{e.from_lon:.4f}|{e.to_lat:.4f},{e.to_lon:.4f}|lanes"
        coords = band.get(e.edge_id) or geometry.get(key) or [[e.from_lon, e.from_lat], [e.to_lon, e.to_lat]]
        for lat, lon in path_points(coords):
            i, j = int(math.floor(lat)) - LAT_MIN, int(math.floor(lon)) + 180
            if 0 <= i < nlat and 0 <= j < 360:
                covered[i, j] = True

    dist = coverage_distance(covered, MAX_RING)
    gap = lit & (dist >= GAP) & (dist < 999)
    out = clusters(gap, mass, dist, LAT_MIN)
    if len(out):
        out = out[["cells", "bright_mass", "lat_min", "lat_max", "lon_min", "lon_max",
                   "lat_c", "lon_c", "rings_far"]]
    out.to_csv(OUT, index=False)

    print(f"lit cells: {int(lit.sum())}   lit and >= {GAP} rings from a lane: {int(gap.sum())}")
    print(f"{len(out)} gap clusters -> {OUT.relative_to(ROOT)}")
    if len(out):
        print(out.head(15).to_string(index=False, float_format=lambda v: f"{v:8.1f}"))


if __name__ == "__main__":
    main()
