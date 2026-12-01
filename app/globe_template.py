"""Standalone deck.gl page for the Blue Vector globe.

Why this exists
---------------
The map used to come from ``pydeck.Deck.to_html()``. Two things broke there:

1. pydeck 0.9.3's bundled frontend (deck.gl 9.3) has no ``GlobeView`` class
   registered, so ``View(type="GlobeView")`` was silently dropped and the page
   fell back to a flat MapView whose mapbox-gl canvas stayed at its 400x300
   default inside the Streamlit iframe.
2. The overlay was an f-string, and an f-string turns ``\\'`` into ``'``, so the
   generated popup buttons contained ``bvRemoveEdge('' + id + '')``. That is a
   JavaScript syntax error, which killed the whole overlay script: no KPIs, no
   click handling, no iframe resize.

This module emits one self-contained page instead: deck.gl 9.3 from jsDelivr
with ``GlobeView``, land outlines from Natural Earth land-110m via TopoJSON,
and the same panels/copy as before. Placeholders use ``@@NAME@@`` tokens and
plain ``str.replace`` so nothing in the JS or CSS has to be escaped.
"""

GLOBE_HTML = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Blue Vector</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800;900&display=swap');

html, body {
  width: 100% !important; height: 100% !important;
  max-width: 100% !important; overflow: hidden !important;
  margin: 0; background: #020817 !important;
}
* { box-sizing: border-box; font-family: 'Inter', system-ui, sans-serif; }
#map { position: absolute; inset: 0; width: 100%; height: 100%; }

/* ── Panel base ─────────────────────────────────────────────────────────── */
.bv-panel {
  position: fixed;
  background: rgba(2, 8, 23, 0.86);
  -webkit-backdrop-filter: blur(20px) saturate(1.4);
  backdrop-filter: blur(20px) saturate(1.4);
  border: 1px solid rgba(56, 189, 248, 0.15);
  border-radius: 16px;
  color: #e2e8f0;
  padding: 15px 14px;
  z-index: 999;
  box-shadow: 0 8px 40px rgba(0,0,0,0.6);
}
.bv-panel h2 {
  font-size: 10px; font-weight: 900; letter-spacing: .12em;
  text-transform: uppercase; color: #38bdf8; margin: 0 0 13px;
  display: flex; align-items: center; gap: 7px;
}
.bv-panel h3 {
  font-size: 9px; font-weight: 800; letter-spacing: .1em;
  text-transform: uppercase; color: #334155; margin: 13px 0 7px;
}

/* ── Top bar ─────────────────────────────────────────────────────────────── */
#bv-topbar {
  top: 14px; left: 50%; transform: translateX(-50%);
  display: flex; align-items: center; gap: 10px;
  padding: 10px 20px; border-radius: 40px; white-space: nowrap;
  max-width: calc(100vw - 28px); overflow: hidden;
}
.bv-brand { font-size: 15px; font-weight: 900; letter-spacing: .06em; color: #f8fafc; }
.bv-brand em { color: #38bdf8; font-style: normal; }
.bv-sep { width: 1px; height: 18px; background: rgba(56,189,248,.2); flex-shrink: 0; }
.bv-badge {
  font-size: 10px; font-weight: 800; letter-spacing: .04em;
  border-radius: 20px; padding: 3px 11px; white-space: nowrap;
}
.bv-badge-blue   { background:rgba(56,189,248,.12); border:1px solid rgba(56,189,248,.25); color:#38bdf8; }
.bv-badge-purple { background:rgba(167,139,250,.12); border:1px solid rgba(167,139,250,.25); color:#a78bfa; }
.bv-hz-btn {
  padding: 5px 13px; border-radius: 20px;
  border: 1px solid rgba(239,68,68,.35); background: rgba(239,68,68,.07);
  color: #ef4444; font-size: 10px; font-weight: 800;
  cursor: pointer; transition: all .15s; letter-spacing: .04em; font-family: inherit;
}
.bv-hz-btn.active { background:rgba(239,68,68,.22); border-color:rgba(239,68,68,.6); }
.bv-hz-btn:disabled { border-color: rgba(100,116,139,.25); background: rgba(100,116,139,.06);
  color: #475569; cursor: not-allowed; }
.bv-scn-btn {
  padding: 5px 13px; border-radius: 20px;
  border: 1px solid rgba(56,189,248,.35); background: rgba(56,189,248,.07);
  color: #38bdf8; font-size: 10px; font-weight: 800;
  cursor: pointer; transition: all .15s; letter-spacing: .04em; font-family: inherit;
}
.bv-scn-btn.active { background:rgba(56,189,248,.22); border-color:rgba(56,189,248,.6); }
/* Presets ↔ Custom input: one global switch beside the crisis chips. */
.bv-modebar { margin-bottom: 0; flex-shrink: 0; }
.bv-modebar button { padding: 4px 10px; font-size: 9px; }

/* ── Left panel ───────────────────────────────────────────────────────────── */
#bv-left {
  top: 70px; left: 14px; width: 236px;
  max-height: calc(100vh - 90px); overflow-y: auto; overflow-x: hidden;
}
#bv-left::-webkit-scrollbar { width: 3px; }
#bv-left::-webkit-scrollbar-thumb { background:rgba(56,189,248,.3); border-radius:2px; }

/* ── Right panel ──────────────────────────────────────────────────────────── */
#bv-right {
  top: 70px; right: 14px; width: 220px;
  max-height: calc(100vh - 90px); overflow-y: auto; overflow-x: hidden;
}
#bv-right::-webkit-scrollbar { width: 3px; }
#bv-right::-webkit-scrollbar-thumb { background:rgba(56,189,248,.3); border-radius:2px; }

/* ── Model toggle ─────────────────────────────────────────────────────────── */
.bv-toggle {
  display: flex; border: 1px solid rgba(56,189,248,.18);
  border-radius: 9px; overflow: hidden; margin-bottom: 6px;
  background: rgba(0,0,0,.3);
}
.bv-toggle button {
  flex: 1; padding: 7px 4px; font-size: 10px; font-weight: 800;
  letter-spacing: .04em; border: none; background: transparent;
  color: #334155; cursor: pointer; transition: all .15s; font-family: inherit;
}
.bv-toggle button.active     { background:rgba(56,189,248,.18); color:#38bdf8; }
.bv-toggle button.active-gnn { background:rgba(167,139,250,.18); color:#a78bfa; }
.bv-toggle button:disabled { cursor: not-allowed; color: #1e293b; }
.bv-note {
  font-size: 9px; line-height: 1.5; color: #f59e0b;
  background: rgba(245,158,11,.07); border: 1px solid rgba(245,158,11,.2);
  border-radius: 7px; padding: 7px 8px; margin-bottom: 4px;
}

/* ── KPI cards ────────────────────────────────────────────────────────────── */
.kpi {
  background: rgba(56,189,248,.04); border: 1px solid rgba(56,189,248,.1);
  border-radius: 10px; padding: 9px 11px; margin-bottom: 7px;
}
.kpi-label { font-size:9px; font-weight:700; color:#475569; letter-spacing:.08em; text-transform:uppercase; }
.kpi-value { font-size:20px; font-weight:900; color:#f1f5f9; margin-top:2px; line-height:1; }
/* The unit rides on the same line as the number, one step smaller behind it. */
.kpi-unit  { font-size:12px; font-weight:800; color:#94a3b8; letter-spacing:0; }
.kpi-sub   { font-size:10px; color:#64748b; margin-top:2px; }
/* Which input the panel is solving: measured weeks, or the live scenario. */
.kpi-src-note { font-size:8.5px; line-height:1.5; color:#475569; margin:-1px 0 8px; }
.kpi-warn  { color:#f97316 !important; }
.kpi-crit  { color:#ef4444 !important; }
.brent-box {
  background:rgba(250,204,21,.06); border:1px solid rgba(250,204,21,.18);
  border-radius:10px; padding:10px 11px; margin-top:6px;
}
.brent-label { font-size:8.5px; font-weight:700; color:#64748b; letter-spacing:.05em;
  text-transform:uppercase; white-space:nowrap; }
.brent-value { font-size:19px; font-weight:900; color:#facc15; margin-top:2px; }
.brent-ci    { font-size:10px; color:#64748b; margin-top:2px; }
.brent-unit  { font-size:11px; font-weight:800; color:#ca8a04; letter-spacing:0; }
.brent-spark { display:block; margin-top:6px; overflow:visible; }
.brent-spark text { font-family: inherit; }
/* One week, two numbers: the observation the model is scored against sits beside it. */
.brent-week { font-size:8.5px; font-weight:700; color:#64748b; letter-spacing:.05em;
  text-transform:uppercase; }
.brent-pair { display:flex; gap:6px; margin-top:3px; }
.brent-col  { flex:1; min-width:0; }
.brent-col-label { font-size:8px; font-weight:800; letter-spacing:.07em; color:#475569;
  text-transform:uppercase; }
.brent-num  { font-size:17px; font-weight:900; color:#f1f5f9; line-height:1.15;
  font-variant-numeric:tabular-nums; }
.brent-num.pred { color:#facc15; }
.brent-band { font-size:9px; color:#64748b; margin-top:1px; }
.brent-caption { font-size:8px; line-height:1.45; color:#334155; margin-top:3px; }
.brent-next { margin-top:7px; padding-top:7px; border-top:1px solid rgba(250,204,21,.18); }
.brent-next-head { font-size:8px; font-weight:800; letter-spacing:.06em; color:#64748b;
  text-transform:uppercase; }
.brent-next-value { font-size:13px; font-weight:900; color:#facc15; margin-top:1px; }
.brent-next-value span { font-size:9px; font-weight:600; color:#64748b; }
.brent-next-delta { font-size:9px; color:#f97316; margin-top:1px; }

/* ── Popup ────────────────────────────────────────────────────────────────── */
#bv-popup {
  position: fixed; display: none;
  background: rgba(2,8,23,.97); -webkit-backdrop-filter: blur(24px); backdrop-filter: blur(24px);
  border: 1px solid rgba(56,189,248,.3); border-radius: 14px;
  color: #e2e8f0; padding: 16px 17px;
  min-width: 220px; max-width: 280px; z-index: 1000;
  box-shadow: 0 20px 56px rgba(0,0,0,.7);
}
#bv-popup h4 {
  font-size: 13px; font-weight: 800; color: #38bdf8;
  margin: 0 0 11px; padding-bottom: 10px;
  border-bottom: 1px solid rgba(56,189,248,.14);
}
.pop-row  { display:flex; justify-content:space-between; align-items:center; margin:5px 0; font-size:11px; }
.pop-label { color:#64748b; }
.pop-val  { color:#f1f5f9; font-weight:700; }
.pop-badge {
  display:inline-block; font-size:9px; font-weight:800; letter-spacing:.06em;
  padding:2px 9px; border-radius:20px; margin-bottom:9px;
}
.pb-choke { background:rgba(239,68,68,.18);   color:#ef4444; border:1px solid rgba(239,68,68,.3); }
.pb-lane  { background:rgba(56,189,248,.18);  color:#38bdf8; border:1px solid rgba(56,189,248,.3); }
.pb-conn  { background:rgba(100,116,139,.18); color:#94a3b8; border:1px solid rgba(100,116,139,.3); }
.pb-node  { background:rgba(45,212,191,.18);  color:#2dd4bf; border:1px solid rgba(45,212,191,.3); }
.bv-thr { margin-top:13px; padding-top:11px; border-top:1px solid rgba(56,189,248,.14); }
.bv-thr-head {
  display:flex; justify-content:space-between; align-items:center;
  font-size:9px; font-weight:800; color:#64748b; letter-spacing:.08em;
  text-transform:uppercase; margin-bottom:8px;
}
.bv-thr-head span:last-child { color:#38bdf8; font-size:12px; font-weight:800; letter-spacing:0; }
.bv-thr input[type="range"] {
  -webkit-appearance:none; appearance:none; width:100%; height:3px;
  border-radius:2px; background:rgba(56,189,248,.25); outline:none; cursor:pointer;
}
.bv-thr input[type="range"]::-webkit-slider-thumb {
  -webkit-appearance:none; appearance:none; width:13px; height:13px;
  border-radius:50%; background:#38bdf8; border:none;
  box-shadow:0 0 0 3px rgba(56,189,248,.18); cursor:pointer;
}
.bv-thr input[type="range"]::-moz-range-thumb {
  width:13px; height:13px; border-radius:50%; background:#38bdf8; border:none;
  box-shadow:0 0 0 3px rgba(56,189,248,.18); cursor:pointer;
}
.bv-thr input[type="range"]:disabled { opacity:.35; cursor:not-allowed; }
.bv-thr-hint { font-size:9px; line-height:1.5; color:#334155; margin-top:7px; }
/* Custom disruption: every gate starts open, and only what the reader moves is throttled. */
.bv-cust-note { font-size:8.5px; line-height:1.45; color:#475569; margin:0 0 8px; }
.bv-cust-row  { margin-bottom:7px; }
.bv-cust-head { display:flex; justify-content:space-between; align-items:baseline;
  font-size:9.5px; color:#94a3b8; margin-bottom:3px; gap:6px; }
.bv-cust-head b { color:#38bdf8; font-size:10px; font-weight:800;
  font-variant-numeric:tabular-nums; }
.bv-cust-row input[type="range"] {
  -webkit-appearance:none; appearance:none; width:100%; height:3px;
  border-radius:2px; background:rgba(56,189,248,.25); outline:none; cursor:pointer;
}
.bv-cust-row input[type="range"]::-webkit-slider-thumb {
  -webkit-appearance:none; appearance:none; width:12px; height:12px;
  border-radius:50%; background:#38bdf8; border:none;
  box-shadow:0 0 0 3px rgba(56,189,248,.18); cursor:pointer;
}
.bv-cust-row input[type="range"]::-moz-range-thumb {
  width:12px; height:12px; border-radius:50%; background:#38bdf8; border:none; cursor:pointer;
}
.bv-cust-actions { display:flex; gap:6px; margin-top:9px; }
.bv-cust-actions button {
  flex:1; padding:6px 4px; border-radius:7px; font-size:9px; font-weight:800;
  font-family:inherit; cursor:pointer; letter-spacing:.02em;
}
#bv-cust-apply { border:1px solid rgba(56,189,248,.4); background:rgba(56,189,248,.14); color:#38bdf8; }
#bv-cust-apply:hover { background:rgba(56,189,248,.26); }
#bv-cust-reset { border:1px solid rgba(100,116,139,.3); background:rgba(100,116,139,.08); color:#64748b; }
#bv-cust-reset:hover { color:#e2e8f0; }
.bv-alt {
  margin-top:9px; padding-top:9px; border-top:1px solid rgba(56,189,248,.14);
  font-size:9px; color:#475569; line-height:1.7;
}
.bv-alt button {
  margin:3px 4px 0 0; padding:2px 8px; border-radius:20px;
  border:1px solid rgba(56,189,248,.3); background:rgba(56,189,248,.1);
  color:#38bdf8; font-size:9px; font-weight:800; cursor:pointer; font-family:inherit;
}
.bv-alt button:hover { background:rgba(56,189,248,.22); }
.pop-close {
  position:absolute; top:12px; right:14px; background:none; border:none;
  color:#475569; font-size:16px; cursor:pointer; line-height:1; font-family:inherit;
}
.pop-close:hover { color:#e2e8f0; }

/* ── Legend ───────────────────────────────────────────────────────────────── */
#bv-legend {
  position:fixed; bottom:14px; left:14px;
  background:rgba(2,8,23,.86); -webkit-backdrop-filter:blur(18px); backdrop-filter:blur(18px);
  border:1px solid rgba(56,189,248,.14); border-radius:13px;
  padding:12px 15px; z-index:999;
  /* The key is a shrink-to-fit box, so its widest unbroken line set its width: the flow
     caption alone made it 535 px, which is under the centred player's scrubber. Bounding
     it wraps that caption instead of growing into the transport bar. */
  max-width:240px;
}
/* Once the window is narrow enough that the centred player reaches the key even bounded,
   the key sits above the player (67 px tall, 14 px from the bottom) rather than under it. */
@media (max-width:940px) {
  #bv-legend { bottom:96px; }
}
#bv-legend h3 {
  font-size:9px; font-weight:800; color:#334155;
  letter-spacing:.1em; text-transform:uppercase; margin:0 0 8px;
}

/* ── Removed list ─────────────────────────────────────────────────────────── */
#bv-removed-list { min-height:16px; }
.rm-item {
  display:flex; justify-content:space-between; align-items:center;
  margin-bottom:4px; font-size:11px;
}
.rm-item span { color:#ef4444; }
.rm-item button {
  background:none; border:none; color:#334155; cursor:pointer;
  font-size:12px; line-height:1; padding:0 2px; font-family:inherit;
}
.rm-item button:hover { color:#e2e8f0; }
#bv-clear-btn {
  margin-top:7px; width:100%; padding:6px; border-radius:8px;
  border:1px solid rgba(100,116,139,.3); background:rgba(100,116,139,.1);
  color:#64748b; font-size:10px; font-weight:700; cursor:pointer; font-family:inherit;
}
.bv-hint { font-size:10px; color:#334155; line-height:1.7; }
.bv-hint b { color:#38bdf8; font-weight:700; }
.bv-hint b.nd { color:#2dd4bf; }

/* ── Replay transport ─────────────────────────────────────────────────────── */
#bv-player {
  bottom: 14px; left: 50%; transform: translateX(-50%);
  display: none; padding: 9px 13px; border-radius: 13px;
  min-width: 400px; max-width: calc(100vw - 28px);
}
#bv-player-row { display: flex; align-items: center; gap: 9px; }
#bv-play-btn {
  width: 28px; height: 28px; border-radius: 50%; flex-shrink: 0; padding: 0;
  border: 1px solid rgba(56,189,248,.35); background: rgba(56,189,248,.1);
  color: #38bdf8; font-size: 10px; line-height: 1; cursor: pointer; font-family: inherit;
}
#bv-play-btn:hover { background: rgba(56,189,248,.24); }
.bv-seg {
  display: flex; border: 1px solid rgba(56,189,248,.18);
  border-radius: 8px; overflow: hidden; flex-shrink: 0;
}
.bv-seg button {
  padding: 5px 9px; font-size: 9px; font-weight: 800; letter-spacing: .05em;
  background: transparent; border: none; color: #334155;
  cursor: pointer; font-family: inherit; transition: all .15s;
}
.bv-seg button.active { background: rgba(56,189,248,.18); color: #38bdf8; }
#bv-scrub {
  -webkit-appearance: none; appearance: none; flex: 1; min-width: 90px;
  height: 3px; border-radius: 2px; background: rgba(56,189,248,.25);
  outline: none; cursor: pointer;
}
#bv-scrub::-webkit-slider-thumb {
  -webkit-appearance: none; appearance: none; width: 12px; height: 12px;
  border-radius: 50%; background: #38bdf8; border: none;
  box-shadow: 0 0 0 3px rgba(56,189,248,.18); cursor: pointer;
}
#bv-scrub::-moz-range-thumb {
  width: 12px; height: 12px; border-radius: 50%; background: #38bdf8;
  border: none; cursor: pointer;
}
#bv-replay-date {
  font-size: 10px; font-weight: 800; color: #f1f5f9;
  font-variant-numeric: tabular-nums; min-width: 60px; text-align: right; flex-shrink: 0;
}
#bv-replay-note {
  font-size: 8.5px; color: #334155; margin-top: 6px;
  line-height: 1.5; text-align: center; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis;
}
#bv-player.replaying #bv-replay-note { color: #f59e0b; }

/* ── Narrow viewports (laptops in a split window, phones) ─────────────────── */
/* Four scenario pills plus the brand need more room than the original two, so
   the brand gives way first and the pills tighten — clipping the Hormuz or a
   scenario control would leave a mode unreachable. */
@media (max-width: 1200px) {
  .bv-brand, .bv-sep { display: none; }
  #bv-topbar { padding: 8px 12px; gap: 7px; }
  .bv-scn-btn, .bv-hz-btn { font-size: 9px; padding: 4px 10px; }
}
@media (max-width: 900px) {
  .bv-brand, .bv-sep { display: none; }
  #bv-topbar { padding: 8px 12px; gap: 7px; }
  .bv-badge { font-size: 9px; padding: 2px 8px; }
  #bv-left  { width: 196px; top: 60px; padding: 12px 12px; }
  #bv-right { width: 186px; top: 60px; padding: 12px 12px; }
  .kpi-value { font-size: 17px; }
  #bv-legend { display: none; }
  #bv-player { min-width: 0; width: calc(100vw - 28px); }
}
/* ── Phone layout ─────────────────────────────────────────────────────────── */
/* The two panels become bottom sheets. Two floating buttons open them, so the
   map is unobstructed on a phone instead of sitting under two fixed columns. */
#bv-mtabs {
  display: none; position: fixed; right: 10px; top: 50%; transform: translateY(-50%);
  flex-direction: column; gap: 7px; z-index: 1300;
}
.bv-mtab {
  padding: 8px 10px; border-radius: 20px;
  border: 1px solid rgba(56,189,248,.3); background: rgba(2,8,23,.92);
  color: #38bdf8; font-size: 9px; font-weight: 800; letter-spacing: .04em;
  font-family: inherit; line-height: 1; cursor: pointer;
  box-shadow: 0 4px 18px rgba(0,0,0,.5);
}
.bv-mtab.on { background: rgba(56,189,248,.22); border-color: rgba(56,189,248,.6); }
.bv-sheet-x {
  display: none; position: absolute; top: 8px; right: 9px;
  width: 24px; height: 24px; border: none; border-radius: 50%;
  background: rgba(100,116,139,.15); color: #94a3b8;
  font-size: 13px; line-height: 1; font-family: inherit; cursor: pointer; z-index: 2;
}
@media (max-width: 700px) {
  /* One swipeable row: clipping would make the last crisis chip unreachable. */
  #bv-topbar {
    top: 8px; left: 8px; right: 8px; transform: none; max-width: none;
    justify-content: flex-start; overflow-x: auto; overflow-y: hidden;
    padding: 7px 10px; gap: 6px; border-radius: 14px;
    scrollbar-width: none; -webkit-overflow-scrolling: touch;
  }
  #bv-topbar::-webkit-scrollbar { display: none; }
  #bv-topbar > * { flex-shrink: 0; }
  .bv-scn-btn, .bv-hz-btn { font-size: 9px; padding: 4px 9px; letter-spacing: 0; }
  #bv-mtabs { display: flex; }
  #bv-left, #bv-right {
    display: none; top: auto; bottom: 8px; left: 8px; right: 8px;
    width: auto; max-height: 72vh; padding: 14px 14px 12px; z-index: 1400;
  }
  #bv-left.mobile-open, #bv-right.mobile-open { display: block; }
  .bv-sheet-x { display: block; }
  #bv-player { bottom: 8px; width: calc(100vw - 16px); }
  #bv-replay-note { font-size: 8px; }
}
</style>
</head>
<body>

<div id="map"></div>

<!-- Phone: open the two panels as sheets. Hidden at desktop widths. -->
<div id="bv-mtabs">
  <button class="bv-mtab" id="bv-mtab-left" onclick="bvMobilePanel('left')"
          aria-label="Open model controls">⚙ Controls</button>
  <button class="bv-mtab" id="bv-mtab-right" onclick="bvMobilePanel('right')"
          aria-label="Open metrics">📊 Metrics</button>
</div>

<!-- Top bar -->
<div class="bv-panel" id="bv-topbar">
  <div class="bv-brand"><em>BLUE</em>VECTOR&nbsp;🌐</div>
  <div class="bv-sep"></div>
  <div class="bv-toggle bv-modebar" id="bv-ui">
    <button id="bv-ui-presets" class="active" onclick="bvSetUiMode('presets')"
            title="Calibrated crisis scenarios and the sidebar's throttles">Presets</button>
    <button id="bv-ui-custom" onclick="bvSetUiMode('custom')"
            title="Your own disruptions to the all-open baseline">Custom</button>
  </div>
  <div class="bv-sep"></div>
  <button class="bv-scn-btn @@RED_SEA_CLS@@" id="bv-redsea-btn" onclick="bvToggleScenario('red_sea_2024')"
          title="Calibrated 2023–24 Red Sea / Houthi crisis scenario">2023–24 Red Sea Crisis</button>
  <button class="bv-scn-btn @@PANAMA_CLS@@" id="bv-panama-btn" onclick="bvToggleScenario('panama_drought_2023')"
          title="Calibrated 2023–24 Panama Canal drought scenario">2023–24 Panama Drought</button>
  <button class="bv-scn-btn @@EVER_GIVEN_CLS@@" id="bv-evergiven-btn" onclick="bvToggleScenario('ever_given_2021')"
          title="Calibrated 2021 Ever Given Suez blockage scenario">2021 Ever Given Blockage</button>
  <button class="bv-hz-btn" id="bv-hz-btn" onclick="bvSeekCrisis('hormuz_2026')"
          title="Jump the replay to the first measured week of the 2026 Hormuz crisis">🛢&nbsp;Hormuz Crisis 2026</button>
</div>

<!-- Left panel -->
<div class="bv-panel" id="bv-left">
  <button class="bv-sheet-x" onclick="bvMobilePanel('none')" aria-label="Close controls">✕</button>
  <h2>⚙&nbsp; Model Controls</h2>
  <div class="bv-toggle">
    <button id="bv-btn-flow" class="@@FLOW_CLS@@" onclick="bvSetModel('flow')">Flow Model</button>
    <button id="bv-btn-gnn"  class="@@GNN_CLS@@"  onclick="bvSetModel('gnn')" @@GNN_DISABLED@@>GNN</button>
  </div>
  @@GNN_NOTE@@
  <div id="bv-custom" style="display:none">
    <h3>Custom Disruption</h3>
    <div class="bv-cust-note">Annual Comtrade demand · one static solve, no weekly replay.</div>
    @@CUSTOM_ROWS@@
    <div class="bv-cust-actions">
      <button id="bv-cust-apply" onclick="bvApplyCustom()">Solve disruption</button>
      <button id="bv-cust-reset" onclick="bvResetCustom()">All open</button>
    </div>
  </div>
  <h3>Congestion Scale</h3>
  <!-- Two readings of the same edges. A lane's utilisation never leaves the first band,
       so the continuous scale is what shows it moving. -->
  <div class="bv-toggle" style="margin-bottom:8px">
    <button id="bv-c-util" class="active" onclick="bvColorMode('util')"
            title="Utilisation of the edge's capacity, on the legend's bands">Utilisation</button>
    <button id="bv-c-flow" onclick="bvColorMode('flow')"
            title="Transits ÷ that edge's own 2019–23 mean — one continuous scale for every edge">Flow vs mean</button>
  </div>
  <div id="bv-legend-util">@@LEGEND@@</div>
  <div id="bv-legend-flow" style="display:none">@@LEGEND_FLOW@@</div>
  <h3>Removed Edges</h3>
  <div id="bv-removed-list"></div>
  <button id="bv-clear-btn" onclick="bvClearRemoved()" style="display:none">↺ Restore All</button>
  <h3>Interaction</h3>
  <div class="bv-hint">
    <b>Click edge</b> → inspect &amp; throttle<br>
    <b class="nd">Click node</b> → port attributes<br>
    Drag → @@DRAG_VERB@@&nbsp;·&nbsp;Scroll → zoom
  </div>
</div>

<!-- Right panel -->
<div class="bv-panel" id="bv-right">
  <button class="bv-sheet-x" onclick="bvMobilePanel('none')" aria-label="Close metrics">✕</button>
  <h2 id="bv-kpi-title">📊&nbsp; Model</h2>
  <div id="bv-kpis"></div>
  <!-- Both states run the flow model — only the chokepoints are measured — so the
       toggle says which input it solves on, not whether a model is involved. -->
  <div class="bv-toggle" id="bv-src">
    <button id="bv-src-hist" onclick="bvSource('hist')"
            title="Measured chokepoint throughput for a past week, solved at the Comtrade demand baseline">History</button>
    <button id="bv-src-scen" class="active" onclick="bvSource('model')"
            title="Your current presets or custom disruption, solved on the latest measured week">Model</button>
  </div>
  <div id="bv-src-note" class="kpi-src-note"></div>
  <div id="bv-brent"></div>
</div>

<!-- Pop-up -->
<div id="bv-popup">
  <button class="pop-close" onclick="bvClosePopup()">✕</button>
  <div id="bv-popup-content"></div>
</div>

<!-- Legend -->
<div id="bv-legend">
  <h3 id="bv-legend-title">Edge Utilisation</h3>
  <div id="bv-legend-float"></div>
</div>

<!-- Replay transport: 2019→now, one frame per week or per month -->
<div class="bv-panel" id="bv-player">
  <div id="bv-player-row">
    <button id="bv-play-btn" onclick="bvReplayToggle()" title="Play / pause the replay">▶</button>
    <div class="bv-seg">
      <button id="bv-seg-weekly" class="active" onclick="bvReplayMode('weekly')">Week</button>
      <button id="bv-seg-monthly" onclick="bvReplayMode('monthly')">Month</button>
    </div>
    <input id="bv-scrub" type="range" min="0" max="0" value="0" step="1"
           oninput="bvReplaySeek(this.value)" aria-label="Replay position">
    <div id="bv-replay-date">now</div>
  </div>
  <div id="bv-replay-note">Drag to replay measured weeks · ▶ plays 2019 → now</div>
</div>

<script src="https://cdn.jsdelivr.net/npm/topojson-client@3/dist/topojson-client.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/deck.gl@9.3.12/dist.min.js"></script>
<script>
// ── State ────────────────────────────────────────────────────────────────────
var PATHS     = @@PATHS@@;
var PORTS     = @@PORTS@@;
var JUNCTIONS = @@JUNCTIONS@@;
// Commercial-traffic density, 2008 (NCEAS/NOAA) — the reference picture of where
// ships actually went. A data URI; the flat build draws it under the edges once
// the image has decoded (bitmaps load asynchronously, so the deck is rebuilt).
var DENSITY_IMAGE = "@@DENSITY_IMAGE@@";
var DENSITY_BITMAP = null;
var KPI       = @@KPI@@;
// Replay frames: {weekly|monthly: {labels, u, t, kpis}, anchors}. `u` and `t` hold one
// integer per drawn row per frame — utilisation in hundredths of a percent, weekly
// transits in tenths — so the popup and the colour scale read the frame the map draws.
var REPLAY    = @@REPLAY@@;
// When the page serves the frames as a static file, REPLAY above is empty and this is the
// URL to them: the same file on every rerun, so the browser answers from cache instead of
// the document carrying the whole series each time.
var REPLAY_URL = @@REPLAY_URL@@;
// The scenario a preset click asked the player to jump to (blank on a normal load).
var REPLAY_SEEK = @@REPLAY_SEEK@@;
// `metric` is what the colours mean — 'util' is the legend's bands, 'flow' is each edge
// against its own pre-crisis mean — and survives a frame because it is a reading, not a time.
var bvRp      = { on: false, mode: 'weekly', i: 0, metric: 'util', timer: null };
var BRENT     = @@BRENT@@;
// Weekly Brent, observed against the model's one-week-ahead price: [week, observed, predicted].
var BRENT_SERIES = @@BRENT_SERIES@@;
var REMOVED   = @@REMOVED@@;
var MODEL     = "@@MODEL@@";
var SCENARIO  = "@@SCENARIO_KEY@@";
var THROTTLES = @@THROTTLES@@;
// "globe" or "map": the projection is the only difference between the two
// builds. Picking, the popup, the throttles and the KPI wiring are shared, so
// the two can be compared on identical data.
var VIEW      = "@@VIEW_MODE@@";

// The flat build picks by draw order (see bvPickDeck), so the order has to be
// the order a reader would expect: connector plumbing at the bottom, then lanes,
// then the thick chokepoints on top. Sorting the rows is what makes a click on a
// congested corridor land on that corridor instead of on a lane drawn over it.
(function bvSortForMap() {
  if (VIEW !== 'map') return;
  // Some geometry is written with unwrapped longitudes: a Pacific lane runs
  // 210° → 263.5°, which is −150° → −96.5°. A globe treats those as the same
  // meridian, Web Mercator does not — the row is drawn a world away and the map
  // shows ghost shapes. Shift each row by whole turns so it sits in [−180, 180].
  PATHS.forEach(function (row) {
    var sum = 0;
    row.path.forEach(function (p) { sum += p[0]; });
    var mean = sum / row.path.length;
    var off = mean > 180 ? -360 : (mean < -180 ? 360 : 0);
    if (off) row.path.forEach(function (p) { p[0] += off; });
  });
  [PORTS, JUNCTIONS].forEach(function (list) {
    list.forEach(function (n) { n.lon = ((n.lon + 540) % 360) - 180; });
  });
  var rank = { connector: 0, lane: 1, chokepoint: 2 };
  PATHS = PATHS.slice().sort(function (a, b) {
    var ra = rank[a.edge_type]; if (ra === undefined) ra = 0;
    var rb = rank[b.edge_type]; if (rb === undefined) rb = 0;
    return ra - rb;
  });
})();
// Edges sharing the pixel last clicked, primary first (filled by bvPickAt).
var bvCandidates = [];
var bvPopupAt = { x: 0, y: 0 };
// What the popup is showing, so a replay frame can re-render it in place.
var bvPopupObj = null;
var HAS_GNN   = @@HAS_GNN@@;
// "presets" (the calibrated crises) or "custom" (the reader's own gate throttles).
var UI_MODE   = "@@UI_MODE@@";
// Every gate's custom throughput, so a reload can restore the panel's sliders.
var CUSTOM    = @@CUSTOM_JSON@@;

function bvSetEl(id, html) {
  var el = document.getElementById(id);
  if (el) el.innerHTML = html;
}

// ── Iframe self-resize ───────────────────────────────────────────────────────
// Streamlit gives the component iframe a fixed pixel height. This expands it to
// the parent viewport so the globe is genuinely full-bleed.
(function bvResize() {
  function apply() {
    try {
      var h = window.parent.innerHeight;
      if (!h || h < 200) return;
      var frame = window.frameElement;
      if (!frame) {
        var frames = window.parent.document.querySelectorAll('iframe');
        for (var i = 0; i < frames.length; i++) {
          try { if (frames[i].contentWindow === window) { frame = frames[i]; break; } } catch (e) {}
        }
      }
      if (!frame) return;
      // Trim any residual Streamlit chrome above the frame, not just innerHeight.
      var top = 0;
      try { top = Math.round(frame.getBoundingClientRect().top); } catch (e) {}
      frame.style.height  = Math.max(h - top, 320) + 'px';
      frame.style.width   = '100%';
      frame.style.display = 'block';
      frame.style.marginTop = '0';
    } catch (e) {}
  }
  apply();
  try { window.parent.addEventListener('resize', apply); } catch (e) {}
  window.addEventListener('resize', apply);
  setTimeout(apply, 300);
  setTimeout(apply, 1200);
})();

// ── Traffic-density basemap ──────────────────────────────────────────────────
// One raster of the whole world, stitched and recoloured on the Python side (the
// NCEAS 2008 density layer is a five-class rainbow; it is re-mapped to the
// dashboard's blue ramp so the modelled edges stay the brightest thing on the
// map). It is drawn as a single quad in Web Mercator, so it stays registered to
// the coastlines at every zoom — z3 is about 20 km per pixel.
function bvDensityLayer() {
  // BitmapLayer takes its bounds flat as [left, bottom, right, top]; the whole
  // world in Web Mercator is ±180° by ±85.05°.
  return new deck.BitmapLayer({
    id: 'density-basemap',
    image: DENSITY_BITMAP,
    bounds: [-180, -85.0511, 180, 85.0511],
    pickable: false
  });
}

// ── Layers ───────────────────────────────────────────────────────────────────
// Layer instances must be created afresh for every Deck. deck.gl layer objects
// are single-use: `bvBuildDeck()` finalizes the previous Deck, which tears down
// each layer's state, and handing the same instances to the next Deck makes
// them fail to initialize ("deck: initialization of PathLayer(...): assertion
// failed") — the globe then draws with no edges and no nodes at all.
function bvMakeLayers() {
  var layers = [];

  if (LAND) {
    layers.push(new deck.GeoJsonLayer({
      id: 'land',
      data: LAND,
      // On the flat build the land is drawn as coastlines only: the Afro-Eurasia
      // ring spans both edges of the world, and Web Mercator fills that ring as a
      // rectangle over the whole map (the globe wraps it, so the globe keeps its
      // fill). _normalize does not fix it on this deck.gl build.
      filled: !bvIsMap(),
      stroked: true,
      getFillColor: [10, 30, 58, 255],
      getLineColor: [36, 64, 100, 255],
      lineWidthMinPixels: 1,
      // The Afro-Eurasia ring spans both edges of the world. A globe wraps it, so
      // the ring closes correctly; Web Mercator instead fills it as a rectangle
      // across the whole map. _normalize splits rings at the antimeridian, and is
      // only needed on the flat build.
      _normalize: bvIsMap(),
      pickable: false
    }));
  }

  // The density basemap goes in first, so the modelled edges draw over it.
  if (bvIsMap() && DENSITY_BITMAP) layers.push(bvDensityLayer());

  layers.push(new deck.PathLayer({
    id: 'edges',
    data: PATHS,
    getPath: function (d) { return d.path; },
    getColor: function (d) { return bvEdgeColor(d); },
    getWidth: function (d) { return d.width; },
    // A replay frame changes only the colour band, never the geometry, so the
    // trigger rebuilds that one attribute instead of the whole layer.
    updateTriggers: { getColor: bvReplayKey() },
    widthUnits: 'pixels',
    widthMinPixels: 1,
    widthMaxPixels: 14,
    capRounded: true,
    jointRounded: true,
    pickable: true,
    autoHighlight: true,
    highlightColor: [255, 255, 255, 60]
  }));

  layers.push(new deck.ScatterplotLayer({
    id: 'ports',
    data: PORTS,
    getPosition: function (d) { return [d.lon, d.lat]; },
    getFillColor: [45, 212, 191, 220],
    radiusUnits: 'pixels',
    getRadius: 5,
    radiusMinPixels: 4,
    radiusMaxPixels: 11,
    pickable: true,
    autoHighlight: true,
    highlightColor: [45, 212, 191, 80]
  }));

  layers.push(new deck.ScatterplotLayer({
    id: 'junctions',
    data: JUNCTIONS,
    getPosition: function (d) { return [d.lon, d.lat]; },
    // Purple marks a waypoint no busy lane touches (temporary diagnostic, see
    // MARK_DEAD_TRAFFIC in app/dashboard.py); it is drawn larger so it reads at a glance.
    getFillColor: function (d) { return d.dead ? [168, 85, 247, 255] : [250, 204, 21, 190]; },
    radiusUnits: 'pixels',
    getRadius: function (d) { return d.dead ? 6 : 3.5; },
    radiusMinPixels: 3,
    radiusMaxPixels: 8,
    pickable: true,
    autoHighlight: true,
    highlightColor: [250, 204, 21, 60]
  }));

  return layers;
}

// deck.gl 9.3 exports the globe view as the experimental `_GlobeView` in the
// UMD bundle; fall back to `GlobeView` if a later build promotes it.
var GlobeViewClass = deck.GlobeView || deck._GlobeView;

function bvIsMap() { return VIEW === 'map'; }

// GlobeView has no fitBounds, and its zoom is not Web-Mercator zoom: measured on
// this build the globe's on-screen radius is about 76 * 2^zoom pixels. Pick the
// zoom that makes the globe span ~70% of the shorter side of the viewport.
var mapEl = document.getElementById('map');
var LAND = null;
var deckgl = null;

function bvSize() {
  return [
    mapEl.clientWidth  || window.innerWidth  || 800,
    mapEl.clientHeight || window.innerHeight || 600
  ];
}

function bvFitZoom() {
  var size = bvSize();
  var target = 0.35 * Math.min(size[0], size[1]);
  var z = Math.log2(Math.max(target, 40) / 76);
  return Math.max(0.1, Math.min(3.5, Math.round(z * 20) / 20));
}

// The 2D build shows the whole network at once: Web Mercator cannot fit the
// poles, so the bounds are the latitudes the graph actually occupies
// (−56° to 69° in config/edges.csv).
function bvMapViewState(size) {
  var fit = new deck.WebMercatorViewport({ width: size[0], height: size[1] })
    .fitBounds([[-180, -56], [180, 70]], { padding: 12 });
  return {
    longitude: fit.longitude, latitude: fit.latitude, zoom: fit.zoom,
    pitch: 0, bearing: 0
  };
}

// Deck reads its parent's size once, at construction, and inside a Streamlit
// iframe that parent can still be 0-sized at that moment (leaving a 300x150
// canvas). The size is therefore passed explicitly and the whole Deck is
// rebuilt when the viewport changes. Rebuilding — instead of mutating a live
// Deck with setProps — keeps the layer manager and the picking framebuffer in
// step with the canvas that is actually on screen.
function bvBuildDeck() {
  if (deckgl) {
    try { deckgl.finalize(); } catch (e) {}
    deckgl = null;
  }
  while (mapEl.firstChild) mapEl.removeChild(mapEl.firstChild);
  var size = bvSize();
  var isMap = bvIsMap();
  deckgl = new deck.Deck({
    parent: mapEl,
    width: size[0],
    height: size[1],
    // repeat: true wraps the flat map east-west, so dragging past the
    // antimeridian keeps going instead of stopping at the edge of the world.
    views: [isMap
      ? new deck.MapView({ controller: true, repeat: true })
      : new GlobeViewClass({ controller: true })],
    initialViewState: isMap
      ? bvMapViewState(size)
      : { longitude: 48, latitude: 18, zoom: bvFitZoom() },
    controller: isMap ? { dragRotate: false, touchRotate: false }
                      : { dragRotate: true, touchRotate: true },
    layers: bvMakeLayers(),
    parameters: { clearColor: [0.008, 0.031, 0.09, 1] }
  });
}

bvBuildDeck();

// ── Hit testing ──────────────────────────────────────────────────────────────
// deck.gl 9.3's picking framebuffer is not dependable from this page (it returns
// nothing even while the globe is drawn), so clicks are resolved here instead:
// project the geometry with the live viewport and take the nearest thing under
// the cursor. It is deterministic, and it only ever hits the near hemisphere.
function bvAngleDeg(lon1, lat1, lon2, lat2) {
  var rad = Math.PI / 180;
  var dLat = (lat2 - lat1) * rad;
  var dLon = (lon2 - lon1) * rad;
  var a = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
          Math.cos(lat1 * rad) * Math.cos(lat2 * rad) *
          Math.sin(dLon / 2) * Math.sin(dLon / 2);
  return 2 * Math.asin(Math.min(1, Math.sqrt(a))) / rad;
}

function bvFrontFacing(lon, lat) {
  if (bvIsMap()) return true;   // a flat map has no far side
  var vs = deckgl && deckgl.viewState;
  if (!vs || vs.longitude === undefined) return true;
  // A point is on the far side of the globe once it is 90 degrees from the
  // point the camera looks at; keep a small margin for the limb.
  return bvAngleDeg(lon, lat, vs.longitude, vs.latitude) < 88;
}

function bvPointSegmentDistance(px, py, ax, ay, bx, by) {
  var dx = bx - ax, dy = by - ay;
  var len2 = dx * dx + dy * dy;
  var t = len2 > 0 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
  t = Math.max(0, Math.min(1, t));
  var cx = ax + t * dx, cy = ay + t * dy;
  return Math.sqrt((px - cx) * (px - cx) + (py - cy) * (py - cy));
}

function bvPickAt(px, py) {
  if (!deckgl) return null;
  var vp = deckgl.viewManager.getViewports()[0];
  if (!vp) return null;
  // The flat map repeats east-west, so the cursor can be over a copy one or more
  // worlds away from a feature's real longitude. Shift every candidate into the
  // copy under the cursor before projecting it.
  var clickLon = vp.unproject([px, py])[0];
  function bvWrap(lon) { return lon + 360 * Math.round((clickLon - lon) / 360); }
  var bestNode = null;

  [PORTS, JUNCTIONS].forEach(function (list) {
    list.forEach(function (n) {
      if (!bvFrontFacing(n.lon, n.lat)) return;
      var p = vp.project([bvWrap(n.lon), n.lat]);
      var d = Math.hypot(p[0] - px, p[1] - py);
      if (d <= 9 && (!bestNode || d < bestNode.d)) bestNode = {d: d, obj: n};
    });
  });

  // Several graph edges can follow one polyline over open water — around the
  // Cape of Good Hope the chokepoint E007 and several 30-point lanes share the
  // same route — so their strokes hit at exactly the same distance. Comparing
  // with a strict < meant the first row in PATHS always won and the others could
  // never be opened. Every edge whose stroke covers the pixel is now kept as a
  // candidate, resolved by: genuinely closer, then the thicker stroke (it is the
  // one covering the pixel), then the stroke drawn last. The rest stay reachable
  // from the popup, so no coincident edge is unclickable.
  var hits = [];
  PATHS.forEach(function (row, idx) {
    var pts = row.path;
    var threshold = Math.max(5, row.width * 0.6 + 4);
    var prev = null, prevVisible = false, best = Infinity;
    for (var i = 0; i < pts.length; i++) {
      var visible = bvFrontFacing(pts[i][0], pts[i][1]);
      var p = visible ? vp.project([bvWrap(pts[i][0]), pts[i][1]]) : null;
      if (prev && prevVisible && visible) {
        var d = bvPointSegmentDistance(px, py, prev[0], prev[1], p[0], p[1]);
        if (d <= threshold && d < best) best = d;
      }
      prev = p;
      prevVisible = visible;
    }
    if (best < Infinity) hits.push({ d: best, row: row, i: idx });
  });

  bvCandidates = [];
  var bestEdge = null, bestEdgeD = Infinity;
  if (hits.length) {
    // Connectors are the port-to-junction plumbing: thin 0.8 px lines, and in
    // this graph many are hundreds of nautical miles long (the median is 512 nm,
    // the longest 1,479 nm), so they lie across whole seas and often pass closer
    // to the cursor than the corridor the user is aiming at. A click must land on
    // the lane or chokepoint; a connector is only picked when nothing else is
    // under the cursor.
    var pool = hits.filter(function (h) { return h.row.edge_type !== 'connector'; });
    if (!pool.length) pool = hits;
    var closest = pool[0].d;
    pool.forEach(function (h) { if (h.d < closest) closest = h.d; });
    var near = pool.filter(function (h) { return h.d <= closest + 1.0; });
    near.sort(function (a, b) {
      if (Math.abs(a.d - b.d) > 0.05) return a.d - b.d;
      if (Math.abs(a.row.width - b.row.width) > 0.05) return b.row.width - a.row.width;
      return b.i - a.i;
    });
    bvCandidates = near.map(function (h) { return h.row; });
    bestEdge = near[0].row;
    bestEdgeD = near[0].d;
  }

  // A marker sitting on a corridor (Fujairah on Hormuz, for example) should not
  // swallow clicks on the corridor itself, so a node wins only when it is
  // clearly closer to the cursor than the nearest edge.
  if (bestNode && (!bestEdge || bestNode.d + 2 < bestEdgeD)) return bestNode.obj;
  if (bestEdge) return bestEdge;
  return bestNode ? bestNode.obj : null;
}

// The flat view can use deck.gl's own picking, which the globe view cannot:
// `pickObject` there returns nothing at all, whatever radius or unproject3D is
// passed. On a MapView it returns the object that is actually drawn under the
// pixel, topmost stroke first, so the hit matches what the eye sees instead of
// the hand-rolled nearest-centreline approximation. `bvPickAt` stays as the
// fallback for the (empty) pixels deck declines to resolve.
function bvPickDeck(px, py) {
  if (!deckgl || !deckgl.pickMultipleObjects) return null;
  var picks = [];
  try {
    picks = deckgl.pickMultipleObjects({ x: px, y: py, radius: 3, depth: 4 }) || [];
  } catch (e) { return null; }
  var objs = [], seen = {};
  picks.forEach(function (p) {
    var o = p && p.object;
    if (!o) return;
    var id = o.edge_id || o.node_id;
    if (!id || seen[id]) return;
    seen[id] = 1;
    objs.push(o);
  });
  if (!objs.length) return null;
  // Same rule as the globe: the long connector links may not outrank the
  // corridor they cross.
  var pool = objs.filter(function (o) { return !(o.edge_id && o.edge_type === 'connector'); });
  if (!pool.length) pool = objs;
  // Everything under the cursor stays reachable: deck returns the objects front
  // to back, the first one is the primary and the rest become popup chips (nodes
  // included, so a dot drawn over a corridor never hides the corridor).
  bvCandidates = pool;
  return pool[0];
}

(function bvWireClicks() {
  function handle(e) {
    var rect = mapEl.getBoundingClientRect();
    var x = e.clientX - rect.left;
    var y = e.clientY - rect.top;
    var obj = (bvIsMap() ? bvPickDeck(x, y) : null) || bvPickAt(x, y);
    if (!obj) { bvClosePopup(); return; }
    if (obj.edge_id) {
      bvShowEdgePopup(obj, x, y);
    } else {
      bvShowNodePopup(obj, x, y);
    }
  }
  mapEl.addEventListener('click', handle, true);
})();

// Rebuild on window resize so the globe stays fitted (debounced).
(function bvAutoFit() {
  var timer = null;
  window.addEventListener('resize', function () {
    if (timer) clearTimeout(timer);
    timer = setTimeout(function () { bvBuildDeck(); }, 250);
  });
})();

// The iframe is stretched after load, so re-measure once layout has settled.
setTimeout(function () {
  var size = bvSize();
  if (deckgl && (deckgl.width !== size[0] || deckgl.height !== size[1])) bvBuildDeck();
}, 400);

// Land outlines: Natural Earth 110m, converted from TopoJSON client-side.
// A basemap is deliberately not used — deck.gl's GlobeView does not take a
// MapLibre/Mapbox basemap, and the earlier attempt left a 400x300 stranded
// mapbox-gl canvas behind the globe.
(function bvLoadDensity() {
  if (!bvIsMap() || !DENSITY_IMAGE) return;
  var img = new Image();
  img.onload = function () {
    DENSITY_BITMAP = img;
    bvBuildDeck();
  };
  img.src = DENSITY_IMAGE;
})();

(function bvLoadLand() {
  if (typeof topojson === 'undefined' || !window.fetch) return;
  fetch('https://cdn.jsdelivr.net/npm/world-atlas@2/land-110m.json')
    .then(function (r) { return r.json(); })
    .then(function (topo) {
      LAND = topojson.feature(topo, topo.objects.land);
      bvBuildDeck();
    })
    .catch(function () {});
})();

// ── KPI rendering ────────────────────────────────────────────────────────────
function bvRenderKPIs() {
  var warn = function (v) { return v > 3 ? 'kpi-crit' : v > 1 ? 'kpi-warn' : ''; };
  // A replay frame carries its own five numbers; live mode reads the scenario solve.
  var K = bvKpiView();
  // The five numbers belong to a frame while the player is drawing one, so the heading
  // names the week instead of calling a solved past week "live".
  var f = bvRp.on ? bvFrameFor(bvRp.mode, bvRp.i) : null;
  bvSetEl('bv-kpi-title',
    (f && f.label) ? '📊&nbsp; History · ' + f.label
                   : (UI_MODE === 'custom' ? '📊&nbsp; Custom' : '📊&nbsp; Model'));
  bvSetEl('bv-kpis',
    '<div class="kpi"><div class="kpi-label">Chokepoint Crossings</div>' +
    '<div class="kpi-value">' + K.cp_transits.toLocaleString() + '</div>' +
    '<div class="kpi-sub">tanker transits / week</div></div>' +

    '<div class="kpi"><div class="kpi-label">Rerouted Flow</div>' +
    '<div class="kpi-value">' + K.rerouted_mbw + '</div>' +
    '<div class="kpi-sub">mb/week added corridor traffic</div></div>' +

    '<div class="kpi"><div class="kpi-label">Extra Delay</div>' +
    '<div class="kpi-value ' + warn(K.extra_days) + '">' +
    (K.extra_days >= 0 ? '+' : '') + K.extra_days +
    '<span class="kpi-unit"> d</span></div>' +
    '<div class="kpi-sub">avg voyage days/bbl vs baseline</div></div>' +

    '<div class="kpi"><div class="kpi-label">Suez Europe–Asia Share</div>' +
    '<div class="kpi-value">' + K.suez_share_pct +
    '<span class="kpi-unit">%</span></div>' +
    '<div class="kpi-sub">Suez ÷ (Suez + Cape) tankers</div></div>' +

    '<div class="kpi"><div class="kpi-label">Stranded Volume</div>' +
    '<div class="kpi-value ' + (K.stranded_mbd > 0.5 ? 'kpi-crit' : '') + '">' +
    K.stranded_mbd + '</div>' +
    '<div class="kpi-sub">mb/d unserved demand</div></div>');

  bvSyncSource();
  bvRenderBrent();
}

// ── Where the panel's numbers come from ──────────────────────────────────────
// Neither state is "raw data": only the chokepoints have measured throughput, so every
// edge without a counter is the flow model's answer. What the toggle picks is the input —
// a past week's measured chokepoints, or the current presets and throttles.
function bvSyncSource() {
  var h = document.getElementById('bv-src-hist'), s = document.getElementById('bv-src-scen');
  if (h) h.className = bvRp.on ? 'active' : '';
  if (s) s.className = bvRp.on ? '' : 'active';
  var note = document.getElementById('bv-src-note');
  if (note) note.textContent = bvRp.on
    ? 'Measured chokepoint throughput · demand at the Comtrade baseline'
    : (UI_MODE === 'custom'
        ? 'Custom disruption · one static solve on annual Comtrade demand'
        : 'Current presets & throttles · solved on the latest measured week');
  bvSyncMode();
}

// The Presets/Custom switch owns the left panel's sliders; the right panel only names
// the input it solved.
function bvSyncMode() {
  var p = document.getElementById('bv-ui-presets'), c = document.getElementById('bv-ui-custom');
  if (p) p.className = UI_MODE === 'presets' ? 'active' : '';
  if (c) c.className = UI_MODE === 'custom' ? 'active' : '';
  var panel = document.getElementById('bv-custom');
  if (panel) panel.style.display = UI_MODE === 'custom' ? 'block' : 'none';
  // A custom solve has no weekly frames, so the measured player would be showing a
  // different input. Hide it while Custom is active and show it again for Presets.
  var player = document.getElementById('bv-player');
  if (player) {
    if (UI_MODE === 'custom') {
      bvReplayPause();
      if (bvRp.on) bvReplayLive();
      player.style.display = 'none';
    } else if (REPLAY && REPLAY.weekly && REPLAY.weekly.labels && REPLAY.weekly.labels.length) {
      player.style.display = 'block';
    }
  }
}

// History opens on the newest measured week, so crossing over changes one week, not seven
// years. From there the scrubber is the control: every frame it lands on is a measured week.
function bvSource(mode) {
  if (mode === 'model') {
    if (bvRp.on) bvReplayLive();
    return;
  }
  var m = REPLAY && REPLAY[bvRp.mode];
  if (!m || !m.labels || !m.labels.length) return;
  bvReplayPause();
  bvReplayApply(bvRp.on ? bvRp.i : m.labels.length - 1);
}

// ── Brent ────────────────────────────────────────────────────────────────────
// The card reads one week: the replay frame on screen, or the latest measured week when
// the panel shows the model. Actual and the model's one-week-ahead price sit side by side,
// because a prediction with no observation beside it is not a check on anything.
function bvBrentWeek() {
  if (bvRp.on) {
    var f = bvFrameFor(bvRp.mode, bvRp.i);
    if (f && f.label) return f.label;
  }
  return (BRENT_SERIES && BRENT_SERIES.length)
    ? BRENT_SERIES[BRENT_SERIES.length - 1][0] : null;
}

function bvBrentRow(week) {
  if (!BRENT_SERIES || !BRENT_SERIES.length) return null;
  // The EIA/PortWatch intersection starts later than the replay: do not lend the first
  // observed week's price to an earlier frame.
  if (week < BRENT_SERIES[0][0]) return null;
  var idx = 0;
  for (var i = 0; i < BRENT_SERIES.length; i++) {
    if (BRENT_SERIES[i][0] <= week) idx = i; else break;
  }
  return { i: idx, row: BRENT_SERIES[idx] };
}

function bvRenderBrent() {
  var week = bvBrentWeek();
  var hit = week ? bvBrentRow(week) : null;
  if (!hit) {
    bvSetEl('bv-brent', '<h3>Brent Price</h3><div class="bv-hint">' +
      (BRENT_SERIES && BRENT_SERIES.length
        ? 'No EIA weekly price for this replay week.'
        : 'Weekly Brent series is not in data/processed.') + '</div>');
    return;
  }
  var row = hit.row;
  var obs = parseFloat(row[1]);
  var pred = (row[2] === null || row[2] === undefined) ? null : parseFloat(row[2]);
  var nPred = 0, sumErr = 0;
  BRENT_SERIES.forEach(function (r) {
    if (r[2] === null || r[2] === undefined) return;
    sumErr += Math.abs(parseFloat(r[2]) - parseFloat(r[1]));
    nPred += 1;
  });
  var mae = nPred ? (sumErr / nPred).toFixed(2) : null;

  var html = '<h3>Brent Price</h3><div class="brent-box">' +
    '<div class="brent-week">Week ending ' + row[0] + '</div>' +
    '<div class="brent-pair">' +
      '<div class="brent-col"><div class="brent-col-label">Actual</div>' +
        '<div class="brent-num">$' + obs.toFixed(2) + '</div></div>' +
      '<div class="brent-col"><div class="brent-col-label">Predicted</div>' +
        '<div class="brent-num pred">' +
          (pred === null ? '—' : '$' + pred.toFixed(2)) + '</div></div>' +
    '</div>' +
    (pred === null
      ? '<div class="brent-band">Model prediction starts 2025-11-07</div>'
      : (mae ? '<div class="brent-band">Mean miss $' + mae + ' over ' + nPred + ' weeks</div>' : '')) +
    bvBrentChart(hit.i) +
    '<div class="brent-caption">EIA weekly Brent vs model one week ahead · Ridge on lagged price + Suez share</div>';

  if (!bvRp.on && UI_MODE !== 'custom' && BRENT && BRENT.pred_brent_mean != null) {
    var last = BRENT_SERIES[BRENT_SERIES.length - 1];
    var dt = new Date(last[0] + 'T00:00:00Z');
    dt.setUTCDate(dt.getUTCDate() + 7);
    var ahead = dt.toISOString().slice(0, 10);
    var d = BRENT.delta_brent_mean;
    var ds = (d === null || d === undefined) ? null
      : (d >= 0 ? '+' : '') + parseFloat(d).toFixed(1);
    html += '<div class="brent-next">' +
      '<div class="brent-next-head">Scenario · week ending ' + ahead + '</div>' +
      '<div class="brent-next-value">$' + parseFloat(BRENT.pred_brent_mean).toFixed(1) +
        '<span> 90% $' + parseFloat(BRENT.pred_brent_lower_90).toFixed(1) +
        ' – $' + parseFloat(BRENT.pred_brent_upper_90).toFixed(1) + '</span></div>' +
      (ds ? '<div class="brent-next-delta">Δ baseline ' + ds + ' $/bbl</div>' : '') +
      '</div>';
  }
  bvSetEl('bv-brent', html + '</div>');
}

// 52 weeks ending at the selected week. Hand-drawn: the panel is 190 px wide and a chart
// library would cost more than the points do.
function bvBrentChart(endIdx) {
  if (!BRENT_SERIES || !BRENT_SERIES.length) return '';
  var start = Math.max(0, endIdx - 51), n = endIdx - start + 1;
  if (n < 4) return '';
  var pts = BRENT_SERIES.slice(start, endIdx + 1);
  var W = 196, H = 60, L = 1, R = 6, T = 6, B = 11;
  var vals = [];
  pts.forEach(function (r) {
    if (isFinite(r[1])) vals.push(parseFloat(r[1]));
    if (r[2] !== null && r[2] !== undefined && isFinite(r[2])) vals.push(parseFloat(r[2]));
  });
  if (vals.length < 2) return '';
  var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
  var pad = Math.max((hi - lo) * .1, .4); lo -= pad; hi += pad;
  var X = function (i) { return L + (W - L - R) * i / Math.max(n - 1, 1); };
  var Y = function (v) { return T + (H - T - B) * (1 - (v - lo) / (hi - lo)); };
  var path = function (k) {
    var s = '', pen = false;
    for (var i = 0; i < n; i++) {
      var v = pts[i][k];
      if (v === null || v === undefined || !isFinite(v)) { pen = false; continue; }
      s += (pen ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(parseFloat(v)).toFixed(1);
      pen = true;
    }
    return s;
  };
  var last = n - 1;
  var dot = function (k, color) {
    var v = pts[last][k];
    if (v === null || v === undefined || !isFinite(v)) return '';
    return '<circle cx="' + X(last).toFixed(1) + '" cy="' + Y(parseFloat(v)).toFixed(1) +
           '" r="2.4" fill="' + color + '"/>';
  };
  return '<svg class="brent-spark" viewBox="0 0 ' + W + ' ' + H + '" width="100%" height="' + H + '" ' +
    'role="img" aria-label="Weekly Brent: actual against the model one week ahead">' +
    '<path d="' + path(1) + '" fill="none" stroke="#60a5fa" stroke-width="1.5" opacity=".8"/>' +
    '<path d="' + path(2) + '" fill="none" stroke="#facc15" stroke-width="1.2" ' +
      'stroke-dasharray="3 2" opacity=".85"/>' +
    dot(1, '#60a5fa') + dot(2, '#facc15') +
    '<text x="0" y="' + (H - 1) + '" fill="#334155" font-size="7">' + pts[0][0] + '</text>' +
    '<text x="' + (W - R) + '" y="' + (H - 1) + '" fill="#334155" font-size="7" ' +
      'text-anchor="end">' + pts[n - 1][0] + '</text>' +
    '</svg>';
}

// ── Removed edge list ────────────────────────────────────────────────────────
function bvRenderRemoved() {
  var el  = document.getElementById('bv-removed-list');
  var btn = document.getElementById('bv-clear-btn');
  if (!el) return;
  if (!REMOVED.length) {
    el.innerHTML = '<span class="bv-hint" style="font-style:italic">None</span>';
    if (btn) btn.style.display = 'none';
  } else {
    el.innerHTML = REMOVED.map(function (e) {
      return '<div class="rm-item"><span>' + e + '</span>' +
             '<button onclick="bvRestoreEdge(\'' + e + '\')" title="Restore">✕</button></div>';
    }).join('');
    if (btn) btn.style.display = 'block';
  }
}

// ── Popup ────────────────────────────────────────────────────────────────────
function bvClosePopup() {
  bvPopupObj = null;
  var p = document.getElementById('bv-popup');
  if (p) p.style.display = 'none';
}

// Re-read the popup for the frame on screen. Skipped mid-drag of the throttle, which the
// user is aiming at a number the frame cannot change.
function bvRenderPopup() {
  if (!bvPopupObj) return;
  if (document.activeElement && document.activeElement.id === 'bv-thr') return;
  if (bvPopupObj.edge_id) bvShowEdgePopup(bvPopupObj, bvPopupAt.x, bvPopupAt.y);
  else bvShowNodePopup(bvPopupObj, bvPopupAt.x, bvPopupAt.y);
}

function bvShowAlt(i) {
  var row = bvCandidates[i];
  if (!row) return;
  if (row.edge_id) bvShowEdgePopup(row, bvPopupAt.x, bvPopupAt.y);
  else bvShowNodePopup(row, bvPopupAt.x, bvPopupAt.y);
}

function bvShowEdgePopup(obj, px, py) {
  bvPopupObj = obj;
  bvPopupAt = { x: px, y: py };
  var bc = obj.edge_type === 'chokepoint' ? 'pb-choke' :
           obj.edge_type === 'lane' ? 'pb-lane' : 'pb-conn';
  // Replaying, the popup reads the frame the map is drawing: utilisation and transits are
  // that week's, not the live scenario's. bvReplayApply re-renders it on every frame, so an
  // open popup moves with the map instead of freezing on the moment it was opened.
  var rpFrame  = bvRp.on ? bvFrameFor(bvRp.mode, bvRp.i) : null;
  var onFrame  = !!(rpFrame && typeof obj.u === 'number' && typeof obj.t === 'number');
  var utilPct  = onFrame ? obj.u / 100 : obj.util_pct;
  var transNow = onFrame ? obj.t / 10 : obj.transits;
  var ratio    = (obj.ref > 0 && typeof transNow === 'number') ? transNow / obj.ref : null;
  var uc = utilPct > 95 ? '#ef4444' : utilPct > 70 ? '#f97316' :
           utilPct > 40 ? '#facc15' : '#38bdf8';
  var utilTxt  = (utilPct >= 1 ? Number(utilPct).toFixed(1)
                               : Number(utilPct).toFixed(2)) + '%';
  var transTxt = Number(transNow).toFixed(1);
  var ratioColor = ratio === null ? '#f1f5f9' :
                   ratio > 1.05 ? '#facc15' : ratio < 0.85 ? '#38bdf8' : '#f1f5f9';
  // The rows a frame cannot supply still come from the solve; the divider says so rather
  // than letting two different weeks' numbers sit in one list unlabelled.
  var solveHead = onFrame
    ? '<div style="font-size:8.5px;font-weight:800;letter-spacing:.08em;color:#334155;' +
      'margin:9px 0 2px">LIVE SCENARIO SOLVE</div>'
    : '';
  var rpNote = onFrame
    ? '<div class="bv-note">Replay ' + rpFrame.label +
      ' — utilisation, transits and ratio are that frame\'s; rows under the divider are the live solve.</div>'
    : '';
  var html =
    '<h4>' + obj.edge_id + '</h4>' + rpNote +
    '<span class="pop-badge ' + bc + '">' + String(obj.edge_type || 'edge').toUpperCase() + '</span>' +
    (obj.passage ? ' <span class="pop-badge pb-lane" style="background:rgba(167,139,250,.15);color:#a78bfa;border-color:rgba(167,139,250,.3)">' + obj.passage + '</span>' : '') +
    '<div class="pop-row"><span class="pop-label">Utilization</span><span class="pop-val" style="color:' + uc + '">' + utilTxt + '</span></div>' +
    '<div class="pop-row"><span class="pop-label">Transits / wk</span><span class="pop-val">' + transTxt + '</span></div>' +
    (ratio !== null
      ? '<div class="pop-row"><span class="pop-label">vs own 2019–23 mean</span>' +
        '<span class="pop-val" style="color:' + ratioColor + '">' + ratio.toFixed(2) + '×</span></div>'
      : '') +
    solveHead +
    '<div class="pop-row"><span class="pop-label">Corridor Delay</span><span class="pop-val">+' + obj.delay_days + ' d</span></div>' +
    '<div class="pop-row"><span class="pop-label">Volume</span><span class="pop-val">' + obj.volume_mbd + ' mb/d</span></div>' +
    '<div class="pop-row"><span class="pop-label">Length</span><span class="pop-val">' + (obj.length_nm || 0).toLocaleString() + ' nm</span></div>' +
    (obj.cost_per_bbl ? '<div class="pop-row"><span class="pop-label">Cost / bbl</span><span class="pop-val">$' + obj.cost_per_bbl + '</span></div>' : '') +
    (obj.anomaly_z ? '<div class="pop-row"><span class="pop-label">Anomaly Z</span><span class="pop-val">' + obj.anomaly_z + '</span></div>' : '') +
    '<div class="bv-thr">' +
      '<div class="bv-thr-head"><span>Edge throttle</span>' +
        '<span id="bv-thr-val">' + obj.throughput_pct + '%</span></div>' +
      // The slider sets the throughput fraction the flow solver routes on this
      // edge (1.0 = open, 0.0 = closed). `throughput_pct` is that same fraction,
      // so the control starts where the current solve left it.
      '<input type="range" id="bv-thr" min="0" max="100" step="5" value="' + obj.throughput_pct + '"' +
      (MODEL === 'gnn' ? ' disabled' : '') +
      ' oninput="bvThrottleInput(this.value)"' +
      ' onchange="bvSetEdgeThrottle(\'' + obj.edge_id + '\', this.value)">' +
      '<div class="bv-thr-hint">' +
        (onFrame ? 'Drives the live solve, not the frame on screen. ' : '') +
        (MODEL === 'gnn'
          ? 'GNN predictions are fixed per scenario — switch to the flow model to throttle this edge.'
          : 'Share of pre-event throughput the model still carries here. 0% closes the edge and the crude re-routes.') +
      '</div>' +
    '</div>' +
    (bvCandidates.length > 1
      ? '<div class="bv-alt">Also at this point: ' +
        bvCandidates.map(function (c, i) {
          var key = c.edge_id || c.node_id;
          return key === obj.edge_id ? '' :
            '<button onclick="bvShowAlt(' + i + ')">' + (c.edge_id || c.name || c.node_id) + '</button>';
        }).join('') + '</div>'
      : '');
  bvSetEl('bv-popup-content', html);
  bvPositionPopup(px, py);
}

function bvShowNodePopup(obj, px, py) {
  bvPopupObj = obj;
  var html =
    '<h4>' + (obj.name || obj.node_id) + '</h4>' +
    '<span class="pop-badge pb-node">' + String(obj.node_type || 'node').toUpperCase() + '</span>' +
    '<div class="pop-row"><span class="pop-label">Node ID</span><span class="pop-val">' + obj.node_id + '</span></div>' +
    '<div class="pop-row"><span class="pop-label">Country</span><span class="pop-val">' + (obj.country || '—') + '</span></div>' +
    '<div class="pop-row"><span class="pop-label">Latitude</span><span class="pop-val">' + parseFloat(obj.lat).toFixed(2) + '°</span></div>' +
    '<div class="pop-row"><span class="pop-label">Longitude</span><span class="pop-val">' + parseFloat(obj.lon).toFixed(2) + '°</span></div>' +
    // A dot can sit on top of a corridor; the corridor is one chip away rather
    // than unreachable.
    (bvCandidates.length > 1
      ? '<div class="bv-alt">Also at this point: ' +
        bvCandidates.map(function (c, i) {
          var key = c.edge_id || c.node_id;
          return key === obj.node_id ? '' :
            '<button onclick="bvShowAlt(' + i + ')">' + (c.edge_id || c.name || c.node_id) + '</button>';
        }).join('') + '</div>'
      : '');
  bvSetEl('bv-popup-content', html);
  bvPositionPopup(px, py);
}

function bvPositionPopup(px, py) {
  var popup = document.getElementById('bv-popup');
  if (!popup) return;
  popup.style.display = 'block';
  requestAnimationFrame(function () {
    var pw = popup.offsetWidth  || 260;
    var ph = popup.offsetHeight || 220;
    var vw = window.innerWidth;
    var vh = window.innerHeight;
    var x = px + 16, y = py - 24;
    if (x + pw > vw - 10) x = px - pw - 16;
    if (y + ph > vh - 10) y = vh - ph - 10;
    if (y < 10) y = 10;
    if (x < 10) x = 10;
    popup.style.left = x + 'px';
    popup.style.top  = y + 'px';
  });
}

// ── Actions → Streamlit query params ─────────────────────────────────────────
// Every control in this page has to make the Streamlit app rerun, and the only
// channel that survives the embed is a query param on the app's own URL.
// Writing `window.parent.location` from here is silently dropped: `st.iframe`
// sandboxes the embed without `allow-top-navigation`, so the write is refused
// and the button appears dead. The embed is same-origin (`allow-same-origin`
// plus a `srcdoc` document), so the parent's DOM is reachable — the resize
// helper above already edits the frame element. Navigate by handing the URL to
// a script element that executes in the Streamlit page itself, where the
// iframe sandbox does not apply.
function bvNavigate(params, keepThrottles) {
  var url;
  try {
    url = new URL(window.parent.location.href);
  } catch (e) {
    return;
  }
  Object.keys(params).forEach(function (k) { url.searchParams.set(k, params[k]); });
  // A click reloads the app, which starts a fresh Streamlit session, so the
  // rest of the globe's state has to travel with the action or the controls
  // would undo each other (a Hormuz press would drop the GNN selection, a
  // model press would reset the scenario and the edge throttles).
  url.searchParams.set('bv_scenario', SCENARIO);
  url.searchParams.set('bv_model', MODEL);
  url.searchParams.set('bv_ui_mode', UI_MODE);
  var custom = Object.keys(CUSTOM).map(function (k) {
    return k + ':' + Number(CUSTOM[k]).toFixed(2);
  });
  if (custom.length) url.searchParams.set('bv_custom', custom.join(','));
  if (keepThrottles !== false) {
    var thr = Object.keys(THROTTLES).map(function (k) {
      return k + ':' + THROTTLES[k];
    });
    if (thr.length) url.searchParams.set('bv_throttles', thr.join(','));  // gitleaks:allow
  }
  var target = url.toString();

  try {
    var doc = window.parent.document;
    var script = doc.createElement('script');
    script.textContent = 'window.location.href = ' + JSON.stringify(target) + ';';
    (doc.body || doc.documentElement).appendChild(script);
    script.remove();
    return;
  } catch (e) {}

  // Last resort for embeds that block inline scripts: try the direct write.
  try { window.parent.location.href = target; } catch (e) {}
}

function bvThrottleInput(pct) {
  var el = document.getElementById('bv-thr-val');
  if (el) el.textContent = pct + '%';
}

// The slider is the edge's throttle in the flow model, not a UI flag: the app
// reruns run_scenario({edge_id: fraction}), so the popup, the KPIs and the
// colours all come from that solve.
function bvSetEdgeThrottle(eid, pct) {
  var frac = Math.round(Number(pct)) / 100;
  bvClosePopup();
  bvNavigate({ bv_action: 'set_throttle', bv_value: eid,
               bv_throttle: frac.toFixed(2) });
}

function bvRestoreEdge(eid) {
  REMOVED = REMOVED.filter(function (e) { return e !== eid; });
  bvClosePopup();
  bvRenderRemoved();
  bvNavigate({ bv_action: 'restore_edge', bv_value: eid });
}

function bvClearRemoved() {
  var ids = REMOVED.join(',');
  REMOVED = [];
  bvRenderRemoved();
  bvNavigate({ bv_action: 'clear_removed', bv_value: ids });
}

function bvSetModel(mode) {
  if (mode === 'gnn' && !HAS_GNN) return;
  MODEL = mode;
  document.getElementById('bv-btn-flow').className = mode === 'flow' ? 'active' : '';
  document.getElementById('bv-btn-gnn').className  = mode === 'gnn'  ? 'active-gnn' : '';
  bvNavigate({ bv_action: 'set_model', bv_value: mode });
}

function bvSeekCrisis(key) {
  // A measured crisis, not a scenario: move the player to its first measured week and
  // leave the model input (preset or custom) untouched.
  if (!REPLAY || !REPLAY.weekly) return;
  bvSeekScenario(key);
}

// ── Presets / custom disruption ──────────────────────────────────────────────
// Phone sheets: only one panel is open at a time, and the open button reports it.
function bvMobilePanel(which) {
  var left = document.getElementById('bv-left');
  var right = document.getElementById('bv-right');
  if (!left || !right) return;
  var target = which === 'left' ? left : (which === 'right' ? right : null);
  var wasOpen = !!target && target.classList.contains('mobile-open');
  left.classList.remove('mobile-open');
  right.classList.remove('mobile-open');
  if (target && !wasOpen) target.classList.add('mobile-open');
  var tl = document.getElementById('bv-mtab-left');
  var tr = document.getElementById('bv-mtab-right');
  if (tl) tl.classList.toggle('on', !!target && !wasOpen && which === 'left');
  if (tr) tr.classList.toggle('on', !!target && !wasOpen && which === 'right');
}

// A wider window gets the fixed columns back; drop any sheet state left behind.
window.addEventListener('resize', function () {
  if (window.innerWidth <= 700) return;
  ['bv-left', 'bv-right'].forEach(function (id) {
    var p = document.getElementById(id);
    if (p) p.classList.remove('mobile-open');
  });
  ['bv-mtab-left', 'bv-mtab-right'].forEach(function (id) {
    var b = document.getElementById(id);
    if (b) b.classList.remove('on');
  });
});

function bvSetUiMode(mode) {
  if (mode === UI_MODE || (mode !== 'presets' && mode !== 'custom')) return;
  UI_MODE = mode;
  bvSyncMode();
  // Custom solving replaces every preset, so the preset throttles must not ride along.
  bvNavigate({ bv_action: 'set_ui_mode', bv_value: mode }, false);
}

function bvCustomInput(el) {
  var row = el.closest ? el.closest('.bv-cust-row') : null;
  var out = row ? row.querySelector('.bv-cust-val') : null;
  if (out) out.textContent = el.value + '%';
}

function bvCustomValues() {
  var out = {};
  var inputs = document.querySelectorAll('#bv-custom input[type="range"]');
  for (var i = 0; i < inputs.length; i++) {
    out[inputs[i].getAttribute('data-key')] = Math.round(Number(inputs[i].value)) / 100;
  }
  return out;
}

function bvCustomSerialized() {
  return Object.keys(CUSTOM).map(function (k) {
    return k + ':' + Number(CUSTOM[k]).toFixed(2);
  }).join(',');
}

function bvApplyCustom() {
  CUSTOM = bvCustomValues();
  bvNavigate({ bv_action: 'apply_custom', bv_value: bvCustomSerialized() }, false);
}

function bvResetCustom() {
  var inputs = document.querySelectorAll('#bv-custom input[type="range"]');
  for (var i = 0; i < inputs.length; i++) {
    inputs[i].value = 100;
    bvCustomInput(inputs[i]);
    CUSTOM[inputs[i].getAttribute('data-key')] = 1.0;
  }
  bvNavigate({ bv_action: 'apply_custom', bv_value: bvCustomSerialized() }, false);
}

function bvToggleScenario(key) {
  // Switches between a calibrated crisis scenario and the pre-crisis baseline.
  // The sidebar's Scenario selectbox carries the same state, so it follows.
  var next = SCENARIO === key ? 'baseline' : key;
  bvNavigate({ bv_action: 'set_scenario', bv_value: next }, false);
}

// ── Replay ───────────────────────────────────────────────────────────────────
// The measured weekly/monthly throughput frames are precomputed on the Python side
// and embedded, so scrubbing and playback never touch Streamlit: a frame is a colour
// attribute update plus the five KPI numbers.
var BV_BANDS = {
  chokepoint: { '0': [56,189,248,230], '1': [250,204,21,220], '2': [249,115,22,240], '3': [239,68,68,255] },
  lane:       { '0': [56,189,248,170], '1': [250,204,21,185], '2': [249,115,22,200], '3': [239,68,68,210] },
  connector:  { '0': [100,180,255,100], '1': [100,180,255,100], '2': [100,180,255,100], '3': [100,180,255,100] }
};
var BV_CLOSED_COLOR = [60, 60, 80, 90];

// The continuous ramp's stops, mirrored by FLOW_RAMP in app/dashboard.py (which draws the
// key). Ratio 0 → 2 runs blue → cyan → yellow → orange → red; above 2× it saturates.
var BV_FLOW_STOPS = [
  [0.0, [29, 78, 216]], [0.5, [56, 189, 248]], [1.0, [250, 204, 21]],
  [1.5, [249, 115, 22]], [2.0, [239, 68, 68]]
];

// The top-bar chips and the player are two views of one clock: a chip seeks the player to
// its scenario's week, and playing onto that week lights the chip.
var BV_CHIP_IDS = {
  red_sea_2024:        'bv-redsea-btn',
  panama_drought_2023: 'bv-panama-btn',
  ever_given_2021:     'bv-evergiven-btn',
  hormuz_2026:         'bv-hz-btn'
};
// The classes the page's own scenario gave each chip; History lends them to the frame it
// is drawing and hands them back when the panel returns to the Scenario solve.
var BV_CHIP_BASE = {};
Object.keys(BV_CHIP_IDS).forEach(function (k) {
  var el = document.getElementById(BV_CHIP_IDS[k]);
  if (el) BV_CHIP_BASE[k] = el.className;
});

function bvReplayKey() { return [bvRp.on, bvRp.mode, bvRp.i, bvRp.metric].join(':'); }

function bvFrameFor(mode, i) {
  var f = REPLAY && REPLAY[mode];
  if (!f || !f.labels || !f.labels.length) return null;
  var j = Math.max(0, Math.min(i, f.labels.length - 1));
  return { label: f.labels[j], u: f.u[j] || [], t: f.t[j] || [], kpi: f.kpis[j] || [] };
}

// Exactly the cut-offs util_to_color bands on in app/dashboard.py, in percent.
function bvUtilBand(pct) {
  return pct > 95 ? '3' : pct > 70 ? '2' : pct > 40 ? '1' : '0';
}

function bvFlowRamp(ratio, alpha) {
  var r = Math.max(0, Math.min(ratio, 2.0));
  for (var i = 1; i < BV_FLOW_STOPS.length; i++) {
    var lo = BV_FLOW_STOPS[i - 1], hi = BV_FLOW_STOPS[i];
    if (r <= hi[0] || i === BV_FLOW_STOPS.length - 1) {
      var f = Math.max(0, Math.min(1, (r - lo[0]) / (hi[0] - lo[0])));
      return [
        Math.round(lo[1][0] + (hi[1][0] - lo[1][0]) * f),
        Math.round(lo[1][1] + (hi[1][1] - lo[1][1]) * f),
        Math.round(lo[1][2] + (hi[1][2] - lo[1][2]) * f), alpha
      ];
    }
  }
  return BV_CLOSED_COLOR;
}

// A lane at half its norm has to read differently from one at three quarters, which the
// band scale cannot show: this is the reading that makes the small edges legible.
function bvFlowColor(transits, ref, edgeType) {
  var alpha = edgeType === 'chokepoint' ? 235 : edgeType === 'lane' ? 200 : 110;
  // No pre-crisis flow on this edge means nothing to measure it against: it sits at zero
  // on the ramp rather than reading as closed, which is what the grey is for.
  if (!(ref > 0)) return bvFlowRamp(0, alpha);
  if (typeof transits !== 'number') return BV_CLOSED_COLOR;
  return bvFlowRamp(transits / ref, alpha);
}

// Colour of one drawn row: the chosen scale, on the frame when replaying, the solve live.
function bvEdgeColor(d) {
  if (d.is_removed) return BV_CLOSED_COLOR;
  if (bvRp.metric === 'flow') {
    // A frame stores transits in tenths against a `ref` in whole transits; the live solve
    // is already in transits. Mixing the two put every lane above twice its norm.
    var tr = bvRp.on ? d.t / 10 : d.transits;
    if (typeof tr !== 'number') return d.color;
    return bvFlowColor(tr, d.ref, d.edge_type);
  }
  if (!bvRp.on) return d.color;
  if (typeof d.u !== 'number') return BV_CLOSED_COLOR;
  var table = BV_BANDS[d.edge_type] || BV_BANDS.connector;
  return table[bvUtilBand(d.u / 100)] || d.color;
}

function bvAnchorOf(key) {
  var a = REPLAY && REPLAY.anchors && REPLAY.anchors[key];
  return (a && typeof a[bvRp.mode] === 'number') ? a[bvRp.mode] : null;
}

// In History the chips follow the frame, not the solve; in Scenario they go back to the
// classes the page rendered, which is what the sidebar's selectbox says.
function bvSyncChips() {
  var lit = null;
  if (bvRp.on) {
    Object.keys(BV_CHIP_IDS).forEach(function (k) {
      if (bvAnchorOf(k) === bvRp.i) lit = k;
    });
  }
  Object.keys(BV_CHIP_IDS).forEach(function (k) {
    var el = document.getElementById(BV_CHIP_IDS[k]);
    if (!el) return;
    var base = BV_CHIP_BASE[k] || 'bv-scn-btn';
    el.className = base + (bvRp.on && k === lit ? ' active' : '');
  });
}

// The floating key mirrors whichever legend the toggle is showing, so the two can never
// disagree about what a colour means.
function bvSyncLegend() {
  var flow = bvRp.metric === 'flow';
  var src = document.getElementById(flow ? 'bv-legend-flow' : 'bv-legend-util');
  var dst = document.getElementById('bv-legend-float');
  if (src && dst) dst.innerHTML = src.innerHTML;
  var title = document.getElementById('bv-legend-title');
  if (title) title.textContent = flow ? 'Flow vs own 2019–23 mean' : 'Edge Utilisation';
}

function bvColorMode(metric) {
  if (bvRp.metric === metric) return;
  bvRp.metric = metric;
  var util = document.getElementById('bv-c-util'), flow = document.getElementById('bv-c-flow');
  if (util) util.className = metric === 'util' ? 'active' : '';
  if (flow) flow.className = metric === 'flow' ? 'active' : '';
  var lu = document.getElementById('bv-legend-util'), lf = document.getElementById('bv-legend-flow');
  if (lu) lu.style.display = metric === 'util' ? 'block' : 'none';
  if (lf) lf.style.display = metric === 'flow' ? 'block' : 'none';
  bvSyncLegend();
  if (deckgl) deckgl.setProps({ layers: bvMakeLayers() });
  bvRenderPopup();
}

// A chip (or the sidebar) picked this scenario: show the week it is calibrated to.
function bvSeekScenario(key) {
  var a = REPLAY && REPLAY.anchors && REPLAY.anchors[key];
  if (!a || typeof a.weekly !== 'number') { bvReplayLive(); return; }
  var mode = (bvRp.on && typeof a[bvRp.mode] === 'number') ? bvRp.mode : 'weekly';
  bvReplayMode(mode, a[mode]);
}

function bvKpiView() {
  if (!bvRp.on) return KPI;
  var f = bvFrameFor(bvRp.mode, bvRp.i);
  if (!f || !f.kpi.length) return KPI;
  return {
    cp_transits: f.kpi[0], rerouted_mbw: f.kpi[1], extra_days: f.kpi[2],
    suez_share_pct: f.kpi[3], stranded_mbd: f.kpi[4]
  };
}

function bvReplayApply(i) {
  var f = bvFrameFor(bvRp.mode, i);
  if (!f) return;
  bvRp.on = true;
  bvRp.i = Math.max(0, Math.min(i, REPLAY[bvRp.mode].labels.length - 1));
  // Frame values are indexed by the row's own index (PATHS is re-sorted for the map build,
  // so array position is not the row's position).
  for (var r = 0; r < PATHS.length; r++) {
    var ri = typeof PATHS[r].ri === 'number' ? PATHS[r].ri : r;
    PATHS[r].u = f.u[ri];
    PATHS[r].t = f.t[ri];
  }

  var scrub = document.getElementById('bv-scrub');
  if (scrub && String(scrub.value) !== String(bvRp.i)) scrub.value = bvRp.i;
  bvSetEl('bv-replay-date', f.label);
  var note = document.getElementById('bv-replay-note');
  if (note && f.kpi.length > 5) {
    var bm = f.kpi[5];
    note.textContent = 'Measured ' + (bvRp.mode === 'weekly' ? 'weekly' : 'monthly') +
      ' throughput · demand at baseline · ' + bm.toFixed(2) + '% barrel-miles';
  }
  var panel = document.getElementById('bv-player');
  if (panel) panel.classList.add('replaying');

  if (deckgl) deckgl.setProps({ layers: bvMakeLayers() });
  bvRenderKPIs();
  bvSyncChips();
  bvRenderPopup();
}

function bvReplayPause() {
  if (bvRp.timer) { clearInterval(bvRp.timer); bvRp.timer = null; }
  var b = document.getElementById('bv-play-btn');
  if (b) b.textContent = '▶';
}

function bvReplayToggle() {
  if (!REPLAY || !REPLAY[bvRp.mode]) return;
  if (bvRp.timer) { bvReplayPause(); return; }
  var n = REPLAY[bvRp.mode].labels.length;
  // Pressing play at the end of the series starts it over rather than doing nothing.
  if (bvRp.on && bvRp.i >= n - 1) bvReplayApply(0);
  else bvReplayApply(bvRp.on ? bvRp.i : 0);
  var b = document.getElementById('bv-play-btn');
  if (b) b.textContent = '❚❚';
  bvRp.timer = setInterval(function () {
    if (bvRp.i >= n - 1) { bvReplayPause(); return; }
    bvReplayApply(bvRp.i + 1);
  }, 220);
}

function bvReplaySeek(v) {
  bvReplayPause();
  bvReplayApply(parseInt(v, 10) || 0);
}

function bvReplayMode(mode, idx) {
  if (!REPLAY || !REPLAY[mode]) return;
  bvReplayPause();
  bvRp.mode = mode;
  bvRp.i = 0;
  document.getElementById('bv-seg-weekly').className = mode === 'weekly' ? 'active' : '';
  document.getElementById('bv-seg-monthly').className = mode === 'monthly' ? 'active' : '';
  var scrub = document.getElementById('bv-scrub');
  if (scrub) scrub.max = REPLAY[mode].labels.length - 1;
  bvReplayApply(typeof idx === 'number' ? idx : 0);
}

function bvReplayLive() {
  bvReplayPause();
  bvRp.on = false;
  for (var r = 0; r < PATHS.length; r++) { PATHS[r].u = null; PATHS[r].t = null; }
  var panel = document.getElementById('bv-player');
  if (panel) panel.classList.remove('replaying');
  bvSetEl('bv-replay-date', 'now');
  bvSetEl('bv-replay-note', 'Drag to replay measured weeks · ▶ plays 2019 → now');
  if (deckgl) deckgl.setProps({ layers: bvMakeLayers() });
  bvRenderKPIs();
  bvSyncChips();
  bvRenderPopup();
}

function bvInitReplay() {
  if (!REPLAY || !REPLAY.weekly || !REPLAY.weekly.labels || !REPLAY.weekly.labels.length) {
    // No frames on disk means no pre-crisis means either, so the ratio scale would have
    // nothing to divide by: leave the band legend as the only reading.
    var bar = document.getElementById('bv-c-util');
    if (bar && bar.parentNode) bar.parentNode.style.display = 'none';
    return;
  }
  var panel = document.getElementById('bv-player');
  if (panel) panel.style.display = UI_MODE === 'custom' ? 'none' : 'block';
  var scrub = document.getElementById('bv-scrub');
  if (scrub) scrub.max = REPLAY.weekly.labels.length - 1;
}

// ── Init ─────────────────────────────────────────────────────────────────────
bvRenderKPIs();
bvRenderRemoved();
bvSyncLegend();

// Everything that reads the frames: the player, and the week a preset click asked for.
// They are either inline above or, once, from the static file — so the boot waits for
// that fetch rather than hiding a player whose data is a moment behind it.
function bvBootReplay() {
  bvInitReplay();
  // A preset click reloaded the page asking for its own week; everything else opens on the
  // Scenario solve.
  if (REPLAY_SEEK) { bvSeekScenario(REPLAY_SEEK); REPLAY_SEEK = ""; }
}

if (!REPLAY_URL) {
  bvBootReplay();
} else {
  var bvReplaySrc = REPLAY_URL;
  // Resolved against the Streamlit page, because this document is a `srcdoc` embed.
  try { bvReplaySrc = new URL(REPLAY_URL, window.parent.location.href).href; } catch (e) {}
  // The file name is a digest of its contents, so a cached copy is never out of date:
  // `force-cache` skips the revalidation round trip the route's Last-Modified would ask for.
  fetch(bvReplaySrc, { cache: 'force-cache' })
    .then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    })
    .then(function (frames) {
      REPLAY = frames;
      bvBootReplay();
    })
    .catch(function (err) {
      // No frames means no player and no ratio scale, exactly as when none are on disk.
      console.warn('replay frames unavailable:', err && err.message ? err.message : err);
      bvBootReplay();
    });
}

document.addEventListener('click', function (e) {
  if (e.target.closest && !e.target.closest('#bv-popup') && !e.target.closest('#map')) {
    bvClosePopup();
  }
});
</script>
</body>
</html>
'''


def render_globe_html(
    *,
    paths: list[dict],
    ports: list[dict],
    junctions: list[dict],
    kpis: dict,
    brent_data: dict | None,
    brent_series: list | None = None,
    removed_edges: list[str],
    model_mode: str,
    scenario_key: str,
    view_mode: str = "globe",
    throttles: dict[str, float],
    ui_mode: str,
    custom_throttles: dict[str, float],
    custom_rows_html: str,
    gnn_available: bool,
    legend_html: str,
    legend_flow_html: str,
    gnn_note_html: str,
    density_basemap: str = "",
    replay: dict | None = None,
    replay_url: str = "",
    replay_seek: str = "",
) -> str:
    """Fill the template. Tokens are replaced literally, so JS/CSS need no escaping."""
    import json

    tokens = {
        "@@PATHS@@": json.dumps(paths),
        "@@PORTS@@": json.dumps(ports),
        "@@JUNCTIONS@@": json.dumps(junctions),
        "@@KPI@@": json.dumps(kpis),
        "@@BRENT@@": json.dumps(brent_data or {}),
        "@@BRENT_SERIES@@": json.dumps(brent_series or []),
        "@@REMOVED@@": json.dumps(list(removed_edges)),
        "@@MODEL@@": model_mode,
        "@@SCENARIO_KEY@@": scenario_key,
        "@@VIEW_MODE@@": view_mode,
        "@@DRAG_VERB@@": "pan map" if view_mode == "map" else "rotate globe",
        "@@THROTTLES@@": json.dumps({k: round(float(v), 2) for k, v in throttles.items()}),
        "@@RED_SEA_CLS@@": "active" if scenario_key == "red_sea_2024" else "",
        "@@PANAMA_CLS@@": "active" if scenario_key == "panama_drought_2023" else "",
        "@@EVER_GIVEN_CLS@@": "active" if scenario_key == "ever_given_2021" else "",
        "@@HAS_GNN@@": "true" if gnn_available else "false",
        "@@UI_MODE@@": ui_mode,
        "@@CUSTOM_JSON@@": json.dumps({k: round(float(v), 2) for k, v in custom_throttles.items()}),
        "@@CUSTOM_ROWS@@": custom_rows_html,
        "@@FLOW_CLS@@": "active" if model_mode == "flow" else "",
        "@@GNN_CLS@@": "active-gnn" if model_mode == "gnn" else "",
        "@@GNN_DISABLED@@": "" if gnn_available else 'disabled title="No GNN prediction for this input — see the note"',
        "@@GNN_NOTE@@": gnn_note_html,
        "@@DENSITY_IMAGE@@": density_basemap,
        "@@LEGEND@@": legend_html,
        "@@LEGEND_FLOW@@": legend_flow_html,
        "@@REPLAY@@": "{}" if replay_url else json.dumps(replay or {}),
        "@@REPLAY_URL@@": json.dumps(replay_url or ""),
        "@@REPLAY_SEEK@@": json.dumps(replay_seek or ""),
    }
    html = GLOBE_HTML
    for token, value in tokens.items():
        html = html.replace(token, value)
    return html
