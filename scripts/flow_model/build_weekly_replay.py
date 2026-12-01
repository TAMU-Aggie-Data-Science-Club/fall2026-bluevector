"""Build the 2019–2026 capacity replay that the dashboard plays back frame by frame.

Why this exists
---------------
The dashboard's scenario presets invent their throttles (1/7 for Ever Given, 0.65 for the
Red Sea, 24/36 for Panama). PortWatch reports real weekly tanker transits at every chokepoint,
so the honest version is to *measure* the throttle: that week's transits over the chokepoint's
own pre-crisis mean. This script solves the network once per week (and once per month) and
writes the frames, so the globe can replay them in the browser with no Python round trip.

What a frame means
------------------
The OD matrix is one annual Comtrade table, so a frame holds demand constant and only moves
capacity. This is a capacity replay, not a historical simulation: it shows how the network
re-routes when that week's gates are that open, not how much oil actually moved.

Run from the repository root:
    .venv/bin/python scripts/flow_model/build_weekly_replay.py
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.flow_model.scenario_engine import run_scenario

PROCESSED_DIR = ROOT / "data" / "processed"

# Gates whose weekly count measures a door's capacity. The Cape of Good Hope is deliberately
# absent: its weekly count measures how much traffic *chose* the detour, not how much the Cape
# can pass, so throttling it would invent a closure it does not have. Magellan reports as
# "chili" and is the E052 strait edge, so its measured count is a gate like the others.
GATE_PASSAGES = (
    "suez",
    "babalmandab",
    "ormuz",
    "malacca",
    "panama",
    "chili",
    "bosporus",
    "gibraltar",
    "sunda",
)

# Reference window: everything before the Red Sea crisis. Throttle 1.0 means "at its own
# pre-crisis norm", which is what the baseline solve represents.
REF_START = "2019-01-01"
REF_END = "2023-09-30"


def reference_throughput(weekly: pd.DataFrame) -> dict[str, float]:
    """Mean weekly transits per gate over the pre-crisis window."""
    ref = weekly[(weekly["week_ending"] >= REF_START) & (weekly["week_ending"] <= REF_END)]
    means = ref.groupby("searoute_passage")["weekly_tanker_transits"].mean()
    return {p: float(means[p]) for p in GATE_PASSAGES if p in means.index and means[p] > 0}


def frames(weekly: pd.DataFrame, ref: dict[str, float]) -> list[tuple[str, str, dict[str, float]]]:
    """(granularity, period label, throttles) for every week and every calendar month."""
    wide = (
        weekly[weekly["searoute_passage"].isin(ref)]
        .pivot(index="week_ending", columns="searoute_passage", values="weekly_tanker_transits")
        .sort_index()
    )
    wide = wide.fillna(0.0)

    out: list[tuple[str, str, dict[str, float]]] = []
    for when, row in wide.iterrows():
        throttles = {p: min(max(float(row.get(p, 0.0)) / ref[p], 0.0), 1.0) for p in ref}
        out.append(("weekly", str(when.date()), throttles))

    # Monthly frames use the month's mean weekly throughput, so the month is one honest
    # aggregate rather than "whichever week it happened to start on".
    monthly = wide.resample("MS").mean()
    for when, row in monthly.iterrows():
        throttles = {p: min(max(float(row.get(p, 0.0)) / ref[p], 0.0), 1.0) for p in ref}
        out.append(("monthly", str(when.date()), throttles))
    return out


def kpis(edge_flows: pd.DataFrame, summary: dict) -> dict:
    """The same five numbers the globe shows live, plus the barrel-mile change."""
    # Added corridor volume, in the barrels-per-week the solver works in (not a daily rate).
    rerouted_mbw = float(
        edge_flows.loc[edge_flows["delta_volume_bbl"] > 0, "delta_volume_bbl"].sum() / 1e6
    )
    cp = edge_flows[edge_flows["edge_type"] == "chokepoint"]["tanker_transits"].sum()
    return {
        "cp_transits": int(round(float(cp))),
        "rerouted_mbw": round(rerouted_mbw, 1),
        "extra_days": round(float(summary.get("extra_voyage_days", 0.0)), 1),
        "suez_share_pct": round(float(summary.get("suez_tanker_share", 0.0)) * 100.0, 1),
        "stranded_mbd": round(float(summary.get("stranded_barrels", 0.0)) / 7.0 / 1e6, 2),
        "barrel_miles_pct": round(float(summary.get("pct_change_barrel_miles", 0.0)), 3),
    }


def main() -> None:
    weekly = pd.read_parquet(PROCESSED_DIR / "chokepoint_weekly_attributes.parquet")
    weekly["week_ending"] = pd.to_datetime(weekly["week_ending"])
    ref = reference_throughput(weekly)
    print(f"reference throughput (weekly transits): { {k: round(v, 1) for k, v in ref.items()} }")

    plan = frames(weekly, ref)
    print(f"{sum(1 for g, _, _ in plan if g == 'weekly')} weekly frames, "
          f"{sum(1 for g, _, _ in plan if g == 'monthly')} monthly frames")

    flow_rows: list[dict] = []
    kpi_rows: list[dict] = []
    for n, (granularity, period, throttles) in enumerate(plan, 1):
        frame_id = f"{granularity}:{period}"
        active = {k: v for k, v in throttles.items() if v < 1.0}
        edge_flows, summary = run_scenario(active, f"replay_{period}")
        for row in edge_flows.itertuples():
            flow_rows.append({
                "frame_id": frame_id,
                "granularity": granularity,
                "period": period,
                "edge_id": str(row.edge_id),
                "utilization": round(float(getattr(row, "utilization", 0.0)), 4),
                "tanker_transits": round(float(getattr(row, "tanker_transits", 0.0)), 2),
            })
        kpi_rows.append({"frame_id": frame_id, "granularity": granularity,
                         "period": period, **kpis(edge_flows, summary)})
        if n % 50 == 0:
            print(f"  {n}/{len(plan)} frames", flush=True)

    flows = pd.DataFrame(flow_rows)
    kpi_df = pd.DataFrame(kpi_rows)
    flows.to_parquet(PROCESSED_DIR / "weekly_replay.parquet", index=False)
    kpi_df.to_csv(PROCESSED_DIR / "weekly_replay_kpis.csv", index=False)
    print(f"wrote {len(flows):,} edge-frame rows and {len(kpi_df)} KPI rows to data/processed/")

    # A few anchors a reader can check against the news (all are Friday week-endings).
    for period in ("2021-03-26", "2024-01-26", "2026-09-18", "2026-11-20"):
        hit = kpi_df[(kpi_df.granularity == "weekly") & (kpi_df.period == period)]
        if not hit.empty:
            r = hit.iloc[0]
            print(f"  {period}: cp transits {r.cp_transits}, extra days {r.extra_days}, "
                  f"Suez share {r.suez_share_pct}%")


if __name__ == "__main__":
    main()
