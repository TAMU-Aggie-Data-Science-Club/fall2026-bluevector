"""Draw every lane on the band the survey lights, instead of on searoute's mesh.

searoute returns the shortest path over its own coarse sea graph, which in open
water runs as a chain of straight legs between network points - straight, but
often a few hundred kilometres off the corridor the AIS raster actually shows.
This script keeps searoute's route (so straits, islands and land are respected)
and slides each interior point sideways until it sits on the brightest water,
then writes the result as the geometry every consumer draws and measures.

Method, per lane:
  1. take searoute's path and resample it every ~20 km;
  2. at each sample, step along the local normal in OFFSET_STEP_KM increments up
     to OFFSET_MAX_KM and score the smoothed density (BAND_BLUR_PX box blur);
  3. pick the offset with the best score (minus a small pull towards the
     original), smooth the offsets along the path so the lane bends instead of
     jittering, taper them to zero at both ends so the lane still meets its
     junctions, and drop any point that would fall on land;
  4. keep the snapped line only if it is denser than searoute's: otherwise the
     original path is kept, so no lane is made worse by this pass;
  5. round the result. searoute joins its network points with straight legs, so a
     lane arrives as a chain of kinks; a [1,2,1]/4 smoothing pass turns each kink
     into a bend (endpoints pinned, land avoided) and each lane takes the strongest
     rounding that keeps its drawn line within 2 % of the density it had.

Outputs
  config/lane_geometry.json   {edge_id: [[lon, lat], ...]} for every lane, drawn
                              by app/dashboard.py and measured by the audits.

edge lengths are deliberately left alone: length_nm is the flow model's cost input
and the thing graph_validation check 5a verifies, so the drawn-vs-network gap is
reported rather than silently written back.

No scipy: the box blur is a cumulative-sum filter and the path work is numpy.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import searoute as sr
from global_land_mask import globe

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config"
DENSITY = ROOT / "data/interim/shipping_density_z4.npz"
SEAROUTE_GEOM = ROOT / "data/interim/edge_geometry_searoute.json"

SIZE = 4096
SAMPLE_KM = 20.0
OFFSET_MAX_KM = 360.0
OFFSET_STEP_KM = 24.0
BAND_BLUR_PX = 9          # ~90 km: the width of a busy corridor
PULL_PER_STEP = 0.05      # per OFFSET_STEP_KM, keeps a lane near its own route
SMOOTH_SAMPLES = 21       # ~420 km of path: bends, does not jitter
TAPER_SAMPLES = 8         # ends stay put so the lane meets its junction
MAX_LENGTH_GROWTH = 0.06  # a snapped line may not be more than 6% longer
PATH_SMOOTH_PASSES = 16   # [1,2,1]/4 passes over the resampled path: ~640 km of rounding
PATH_SMOOTH_MIN_DENSITY = 0.98  # a rounded line may not lose more than 2% of its density
NM_PER_KM = 0.539957


def pixel_of(lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    x = ((lon + 180.0) / 360.0 * SIZE).astype(int) % SIZE
    y = ((1.0 - np.arcsinh(np.tan(np.radians(np.clip(lat, -85, 85)))) / np.pi) / 2.0 * SIZE).astype(int)
    return x, np.clip(y, 0, SIZE - 1)


def box_blur(grid: np.ndarray, radius: int) -> np.ndarray:
    pad = np.pad(grid, radius, mode="edge")
    acc = np.cumsum(np.cumsum(pad, axis=0), axis=1)
    acc = np.pad(acc, ((1, 0), (1, 0)))
    k = 2 * radius + 1
    total = acc[k:, k:] - acc[:-k, k:] - acc[k:, :-k] + acc[:-k, :-k]
    return total / (k * k)


def haversine_km(a, b, c, d):
    p1, p2 = math.radians(a), math.radians(c)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def resample(coords, step_km=SAMPLE_KM):
    lats, lons = [], []
    for (x1, y1), (x2, y2) in zip(coords, coords[1:]):
        n = max(1, int(haversine_km(y1, x1, y2, x2) / step_km))
        for k in range(n):
            f = k / n
            lats.append(y1 + (y2 - y1) * f)
            lons.append(x1 + (x2 - x1) * f)
    lats.append(coords[-1][1])
    lons.append(coords[-1][0])
    return np.array(lats), np.array(lons)


def path_density(lat, lon, grid):
    x, y = pixel_of(lat, lon)
    return float(grid[y, x].mean())


def snap(lat, lon, smooth):
    """Slide each interior point onto the brightest water along its normal."""
    n = len(lat)
    if n < 8:
        return lat, lon, 0
    # local east/north unit normal
    d_north = np.gradient(lat)
    d_east = np.gradient(lon) * np.cos(np.radians(lat))
    norm = np.hypot(d_north, d_east)
    norm[norm == 0] = 1.0
    n_north, n_east = -d_east / norm, d_north / norm

    offsets = np.arange(-OFFSET_MAX_KM, OFFSET_MAX_KM + 1e-9, OFFSET_STEP_KM)
    cand_lat = lat[:, None] + (offsets[None, :] * n_north[:, None]) / 111.32
    cand_lon = lon[:, None] + (offsets[None, :] * n_east[:, None]) / (
        111.32 * np.maximum(np.cos(np.radians(lat[:, None])), 1e-3))
    x, y = pixel_of(cand_lat, cand_lon)
    score = smooth[y, x] - PULL_PER_STEP * np.abs(offsets)[None, :] / OFFSET_STEP_KM
    best = np.argmax(score, axis=1)
    chosen = offsets[best]

    # smooth along the path, then taper both ends back to the original route
    kernel = np.ones(SMOOTH_SAMPLES) / SMOOTH_SAMPLES
    chosen = np.convolve(np.pad(chosen, (SMOOTH_SAMPLES, SMOOTH_SAMPLES), mode="edge"), kernel, mode="same")[
        SMOOTH_SAMPLES:-SMOOTH_SAMPLES]
    taper = np.ones(n)
    for i in range(TAPER_SAMPLES):
        w = i / TAPER_SAMPLES
        taper[i] = w
        taper[-1 - i] = w
    chosen = chosen * taper

    out_lat = lat + (chosen * n_north) / 111.32
    out_lon = lon + (chosen * n_east) / (111.32 * np.maximum(np.cos(np.radians(lat)), 1e-3))
    out_lon = ((out_lon + 180.0) % 360.0) - 180.0
    # never place a lane on land: fall back to the original point where it would
    on_land = np.array([globe.is_land(float(a), float(b)) for a, b in zip(out_lat, out_lon)])
    out_lat[on_land] = lat[on_land]
    out_lon[on_land] = lon[on_land]
    return out_lat, out_lon, int(on_land.sum())


def smooth_path(lat, lon, passes=PATH_SMOOTH_PASSES):
    """Round searoute's grid vertices into a curve.

    searoute joins its network points with straight legs, so a lane arrives as a chain of kinks at
    whatever angle the grid happened to give. A [1,2,1]/4 pass over the resampled path turns each
    kink into a bend; the endpoints stay exactly where the junctions are, and any point that would
    end up on land keeps its unsmoothed position. Longitude is unwrapped first so a lane crossing
    the dateline does not average +179 with -179.
    """
    if len(lat) < 5:
        return lat, lon
    cosl = max(math.cos(math.radians(float(np.mean(lat)))), 1e-3)
    lon_unwrapped = np.degrees(np.unwrap(np.radians(lon)))
    x = lon_unwrapped * cosl
    y = lat.astype(float).copy()
    for _ in range(passes):
        nx_ = x.copy()
        ny_ = y.copy()
        nx_[1:-1] = 0.25 * x[:-2] + 0.5 * x[1:-1] + 0.25 * x[2:]
        ny_[1:-1] = 0.25 * y[:-2] + 0.5 * y[1:-1] + 0.25 * y[2:]
        x, y = nx_, ny_
    out_lon = ((x / cosl + 180.0) % 360.0) - 180.0
    out_lat = y
    on_land = np.array([globe.is_land(float(a), float(b)) for a, b in zip(out_lat, out_lon)])
    out_lat[on_land] = lat[on_land]
    out_lon[on_land] = lon[on_land]
    return out_lat, out_lon


def line_density(line, grid):
    """Mean density of the polyline that is actually drawn, sampled every 5 km."""
    lats, lons = [], []
    for (x1, y1), (x2, y2) in zip(line, line[1:]):
        n = max(1, int(haversine_km(y1, x1, y2, x2) / 5.0))
        for k in range(n):
            f = k / n
            lats.append(y1 + (y2 - y1) * f)
            lons.append(x1 + (x2 - x1) * f)
    return path_density(np.array(lats), np.array(lons), grid)


def path_km(lat, lon):
    return float(sum(haversine_km(a, b, c, d) for a, b, c, d in zip(lat, lon, lat[1:], lon[1:])))


def simplify(lat, lon, every=4, min_km=5.0):
    """Thin to every `every`-th point, dropping vertices closer than `min_km`.

    A taper or a land guard can leave two samples a few hundred metres apart, and a polyline
    vertex that close to its neighbour is a visible hook at high zoom: it turns tens of degrees
    over water the lane has not traveled. Those are dropped; the endpoints are kept.
    """
    keep = [(float(lat[0]), float(lon[0]))]
    for la, lo in zip(lat[::every], lon[::every]):
        if haversine_km(keep[-1][0], keep[-1][1], float(la), float(lo)) >= min_km:
            keep.append((float(la), float(lo)))
    if haversine_km(keep[-1][0], keep[-1][1], float(lat[-1]), float(lon[-1])) >= 1.0:
        keep.append((float(lat[-1]), float(lon[-1])))
    else:
        keep[-1] = (float(lat[-1]), float(lon[-1]))
    return [[round(lo, 4), round(la, 4)] for la, lo in keep]


def main() -> None:
    green = np.load(DENSITY)["green"].astype(np.float32)
    smooth = box_blur(green, BAND_BLUR_PX)
    src = json.loads(SEAROUTE_GEOM.read_text())

    edges = pd.read_csv(CONFIG / "edges.csv", dtype=str)
    core_ids = set(pd.read_csv(CONFIG / "edges_core.csv").edge_id)

    geometry, lengths = {}, {}
    improved = kept = 0
    print(f"{'edge':7s} {'nm':>7s} {'dens before':>11s} {'after':>7s} {'shift km':>8s} {'grew':>7s} {'round':>6s}")
    for row in edges[edges.edge_type == "lane"].itertuples():
        key = f"{row.edge_id}|{float(row.from_lat):.4f},{float(row.from_lon):.4f}|{float(row.to_lat):.4f},{float(row.to_lon):.4f}|lanes"
        coords = src.get(key)
        if not coords:   # a lane added since the cache was written
            coords = sr.searoute([float(row.from_lon), float(row.from_lat)],
                                 [float(row.to_lon), float(row.to_lat)],
                                 units="naut", speed_knot=13, restrictions=["northwest"],
                                 append_orig_dest=True)["geometry"]["coordinates"]
        lat, lon = resample(coords)
        # accept on the raw raster: the smoothed field only guides the search, and a lane
        # that scores better on the blur but worse on the survey is not an improvement
        before = path_density(lat, lon, green)
        base_km = path_km(lat, lon)
        s_lat, s_lon, land_fixes = snap(lat, lon, smooth)
        after = path_density(s_lat, s_lon, green)
        grew = path_km(s_lat, s_lon) / base_km - 1.0
        shift = float(np.abs(s_lat - lat).max() * 111.0)
        if after > before * 1.01 and grew <= MAX_LENGTH_GROWTH:
            lat, lon = s_lat, s_lon
            improved += 1
        else:
            after = before
            shift = 0.0
            kept += 1
        # round the kinks searoute left behind; each lane takes the strongest rounding that keeps
        # it on its band, so an open-ocean crossing comes out as a curve and a coastal one stays put
        base_line = simplify(lat, lon)
        base_drawn = line_density(base_line, green)
        line, passes = base_line, 0
        for p in (PATH_SMOOTH_PASSES, 12, 8, 6, 4, 2):
            t_lat, t_lon = smooth_path(lat, lon, p)
            cand = simplify(t_lat, t_lon, every=2 if p >= 8 else 4)
            if line_density(cand, green) >= base_drawn * PATH_SMOOTH_MIN_DENSITY:
                line, passes = cand, p
                break
        geometry[row.edge_id] = line
        # length of the line that is actually drawn
        nm = 0.0
        for (x1, y1), (x2, y2) in zip(line, line[1:]):
            nm += haversine_km(y1, x1, y2, x2) * NM_PER_KM
        lengths[row.edge_id] = nm
        print(f"{row.edge_id:7s} {nm:7.0f} {before:11.1f} {after:7.1f} {shift:8.0f} {grew:7.1%} {passes:6d}")

    (CONFIG / "lane_geometry.json").write_text(json.dumps(geometry, separators=(",", ":")))
    print(f"\n{improved} lanes moved onto a denser band, {kept} kept searoute's path")

    # length_nm stays searoute's network distance on purpose: it is the flow model's cost
    # input and the thing graph_validation check 5a verifies. The drawn line includes the
    # endpoint-to-network legs, so report the gap instead of silently re-pricing the model.
    gap = {}
    for name in ("edges.csv",):
        df = pd.read_csv(CONFIG / name, dtype=str)
        for r in df[df.edge_type == "lane"].itertuples():
            if r.edge_id in lengths:
                gap[r.edge_id] = lengths[r.edge_id] / float(r.length_nm) - 1.0
    if gap:
        bigger = sum(1 for v in gap.values() if v > 0.02)
        print(f"drawn line vs length_nm: median {np.median(list(gap.values())):+.1%}, "
              f"{bigger} lanes more than 2% longer (length_nm left unchanged)")


if __name__ == "__main__":
    main()
