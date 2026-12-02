# Blue Vector on Streamlit Community Cloud

The entry point is `app/dashboard.py`. Its scenarios are conditional simulations, not measurements or validated causal forecasts of a crisis.

The panels read saved model artifacts, so a missing file hides that panel instead of guessing:

| Panel | File |
| --- | --- |
| Live metrics, map colours | weekly replay in Presets; one static flow solve in Custom |
| Brent card | `data/processed/brent_weekly_series.csv` (observed EIA weeks only; the price model's predictions are no longer shown) |
| GNN toggle | `data/processed/gnn_edge_predictions.parquet` (from `scripts/gnn/evaluate_gnn.py`) |
| Custom disruption | the flow solver, run live on the map's own per-chokepoint throttles (all ten gates, Magellan included); the weekly player is hidden because custom has no weekly frames |
| Weekly / monthly replay | `data/processed/weekly_replay.parquet` + `weekly_replay_kpis.csv` (from `scripts/flow_model/build_weekly_replay.py`); chokepoint popups pair modeled transits with measured gate counts from `chokepoint_weekly_attributes.parquet` |

When the GNN file is absent, or the current input has no precomputed prediction, the dashboard disables the GNN control and keeps showing the flow model.

## Phone layout

At 700 px and narrower, the two fixed panels become bottom sheets opened from the **Controls** and **Metrics** buttons at the right edge. The top bar scrolls horizontally so every scenario chip stays reachable, and the replay player spans the screen. The player is hidden in Custom mode because a custom solve has no weekly frames.

## Run locally

From the repository root, use Python 3.13:

```powershell
.venv/Scripts/python.exe -m pip install -r app/requirements.txt
.venv/Scripts/python.exe -m streamlit run app/dashboard.py
```

The pinned direct dependencies are the versions used for local preparation. The default view is the flat 2D Web Mercator map (deck.gl 9.3 `MapView` with the shipping-density basemap); the 3D globe remains available with `BV_MAP=globe`. Both are loaded from jsDelivr inside `app/globe_template.py` (land outlines from `world-atlas`, no mapbox/maplibre basemap), so the browser needs network access to that CDN. PyDeck and Kepler are no longer used: pydeck's bundled frontend has no `GlobeView`, which is what left the map stuck at a 400x300 flat canvas.

## Prepare data without committing it

The full solver requires the existing OD matrix and weekly chokepoint attributes. Package them locally:

```powershell
.venv/Scripts/python.exe scripts/package_dashboard_data.py
```

This creates ignored `data/processed/dashboard_bundle.zip` and its `.sha256` file. No upload occurs. The archive contains exactly the runtime artifacts declared in `app/cloud_data.py`: the OD matrix, the weekly chokepoint attributes, the observed Brent series, the replay frames and KPIs, and the GNN predictions. Configuration and topology come from tracked `config/` files. No raw trade records, credentials or model checkpoints are bundled.

Have the data owner approve the bundle's hosting and access terms before upload: the OD matrix derives from Comtrade and the weekly series from PortWatch; private storage does not automatically authorize public redistribution. See `DATA.md`. Use a durable HTTPS download endpoint returning ZIP bytes directly, not a Drive preview page or an expiring signed URL. No storage provider has yet been selected or provisioned.

In Community Cloud's app settings, enter these two secrets:

```toml
DATA_BUNDLE_URL = "https://YOUR-APPROVED-HOST/versioned-dashboard-bundle.zip"
DATA_BUNDLE_SHA256 = "COPY_THE_64_CHARACTER_HASH_PRINTED_BY_THE_PACKAGER"
```

The app verifies the SHA-256 and archive members before restoring files under ignored `data/`. Restarted cloud instances can restore again. A changed hash downloads a new bundle. When replacing data, restart the app to clear cached graph/solver state. Keep the matching topology, flow parameters and data version together. Do not rely on cloud local disk as durable storage.

Missing or invalid data stops the dashboard explicitly. Solver failures also stop it; no simplified substitute engine runs silently. Never put secret URLs or API credentials into Git. `.streamlit/secrets.toml` is ignored. This dashboard needs no live EIA or Comtrade API keys.

## Deploy and keep one address

1. Publish the approved code to GitHub; local commits are invisible to Community Cloud. The current working branch is `issue-5/integration`; no merge to main is required to test that branch.
2. Sign into https://share.streamlit.io/ with a GitHub identity permitted to deploy this organization repository; organization authorization/admin help may be required.
3. Create app: repository `TAMU-Aggie-Data-Science-Club/fall2026-bluevector`, branch `issue-5/integration`, entry point `app/dashboard.py`. Choose Python 3.13 in advanced settings and enter the data secrets.
4. Reserve an available recognizable subdomain, for example `blue-vector-adsc.streamlit.app`. This example is not reserved or verified. Make visitor access public and test signed out.
5. Keep the same deployed app and subdomain. Subsequent pushes to its selected branch update it at that address. Changing the app's URL or deleting it can break a printed QR. No hosting provider guarantees permanence.
6. After deployment succeeds, create a static QR encoding the actual HTTPS app URL. Export SVG, include the readable URL under it, and test at final printed size on multiple phones. Do not print a QR for localhost, a guessed subdomain or an expiring URL.

Community Cloud sleeps inactive apps after 12 hours; visitors can wake them. Open and exercise the app before the poster session.

## Release checklist

- Data owner approves hosting/access and supplies a stable direct HTTPS URL.
- Code is published; compatible Python/dependencies install on Community Cloud.
- Logs show successful startup, verified data and full-solver execution.
- Baseline, Hormuz full closure and one partially throttled case run successfully.
- Map renders on desktop and mobile, and public visitors need no login.
- Verify every metric against saved model output before relying on it in a demonstration. Added edge flows are not unique rerouted cargo, and summed chokepoint transits are crossings rather than distinct ships.
- GNN/price poster results remain separate retrospective evaluations until explicitly integrated and tested.
- Reserve the final subdomain before generating the poster QR.

Official documentation: [deployment](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy), [dependencies](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/app-dependencies), [secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management), [updates and hibernation](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app).
