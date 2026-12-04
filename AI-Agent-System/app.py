"""
Response operations console: Streamlit dashboard for the disaster-response pipeline.

Run from the AI-Agent-System folder:
    streamlit run app.py
"""

import html
import json
import math
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pydeck as pdk
import streamlit as st

from agents.supervisor.supervisor import PipelineError, SupervisorAgent
from main import load_scenarios

st.set_page_config(page_title="Response Ops Console", page_icon="🛰️", layout="wide")

# ---------------------------------------------------------------------------
# Design tokens
# ---------------------------------------------------------------------------
INK = "#0A1628"        # night-ops navy background
PANEL = "#101F36"      # panel surface
LINE = "#1E3352"       # grid lines and borders
TEXT = "#D8E3F0"
MUTED = "#7F93AD"
SIGNAL = "#4FD1E8"     # system / agent activity
OK = "#3DDC97"
SEVERITY = {1: "#3DDC97", 2: "#9BE15D", 3: "#F5A524", 4: "#FF8A3D", 5: "#FF4D5E"}

METRICS_PATH = Path(__file__).resolve().parent / "ml" / "artifacts" / "metrics.json"


def hex_rgb(h: str, alpha: int = 255) -> list:
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)] + [alpha]


def sev_color(sev) -> str:
    return SEVERITY.get(max(1, min(5, int(round(sev)))), SEVERITY[3])


def esc(x) -> str:
    return html.escape(str(x))


CSS = f"""
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@500;600;700&family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet">
<style>
  html, body, [class*="css"], .stMarkdown, p, li, label, input, textarea {{
    font-family: "IBM Plex Sans", system-ui, sans-serif;
  }}
  .stApp {{
    background-color: {INK};
    background-image:
      linear-gradient({LINE}55 1px, transparent 1px),
      linear-gradient(90deg, {LINE}55 1px, transparent 1px);
    background-size: 48px 48px;
  }}
  header[data-testid="stHeader"] {{ background: transparent; }}
  .block-container {{ padding-top: 1.2rem; padding-bottom: 2rem; max-width: 1500px; }}
  h1, h2, h3, .readout, .ops-title {{ font-family: "Chakra Petch", sans-serif; letter-spacing: .01em; }}
  section[data-testid="stSidebar"] {{ background: {PANEL}; border-right: 1px solid {LINE}; }}
  section[data-testid="stSidebar"] h3 {{ font-size: 1rem; color: {SIGNAL}; margin: 1rem 0 .2rem; }}

  /* Bordered containers become console panels */
  div[data-testid="stVerticalBlockBorderWrapper"] {{
    background: {PANEL}e6; border: 1px solid {LINE} !important; border-radius: 6px;
  }}
  .panel-title {{
    font-family: "Chakra Petch", sans-serif; font-size: 1.02rem; font-weight: 600;
    color: {TEXT}; margin: 0 0 .6rem; display: flex; align-items: baseline; gap: .6rem; flex-wrap: wrap;
  }}
  .panel-title small {{ font-family: "IBM Plex Sans"; font-weight: 400; font-size: .8rem; color: {MUTED}; }}

  /* Status bar */
  .ops-bar {{
    display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: .8rem;
    border: 1px solid {LINE}; background: {PANEL}; border-radius: 6px; padding: .7rem 1rem; margin-bottom: .9rem;
  }}
  .ops-title {{ font-size: 1.45rem; font-weight: 700; color: {TEXT}; display: flex; align-items: center; gap: .7rem; }}
  .ops-title .scn {{ color: {MUTED}; font-weight: 500; font-size: 1.05rem; }}
  .live {{ width: 10px; height: 10px; border-radius: 50%; background: {OK}; box-shadow: 0 0 0 0 {OK}99;
           animation: pulse 2s infinite; display: inline-block; }}
  @keyframes pulse {{ 0% {{ box-shadow: 0 0 0 0 {OK}99; }} 70% {{ box-shadow: 0 0 0 10px {OK}00; }} 100% {{ box-shadow: 0 0 0 0 {OK}00; }} }}
  @media (prefers-reduced-motion: reduce) {{ .live {{ animation: none; }} }}
  .chips {{ display: flex; gap: .45rem; flex-wrap: wrap; }}
  .chip {{ font-size: .78rem; padding: .22rem .6rem; border-radius: 999px; border: 1px solid {LINE};
           color: {TEXT}; background: {INK}; white-space: nowrap; }}
  .chip b {{ color: {SIGNAL}; font-weight: 600; }}
  .chip.ok b {{ color: {OK}; }}

  /* Readouts */
  .readouts {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: .7rem; margin-bottom: .9rem; }}
  .readout-cell {{ border: 1px solid {LINE}; background: {PANEL}; border-radius: 6px; padding: .75rem .9rem;
                   border-left: 3px solid var(--accent, {SIGNAL}); }}
  .readout {{ font-size: 2rem; font-weight: 700; line-height: 1.1; color: {TEXT}; font-variant-numeric: tabular-nums; }}
  .readout span {{ font-size: 1rem; color: {MUTED}; font-weight: 500; }}
  .readout-label {{ font-size: .82rem; color: {MUTED}; margin-top: .15rem; }}
  @media (max-width: 900px) {{ .readouts {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}

  /* Zone board */
  .zone {{ padding: .55rem 0; border-bottom: 1px solid {LINE}; }}
  .zone:last-child {{ border-bottom: none; }}
  .zone-top {{ display: flex; justify-content: space-between; align-items: baseline; gap: .5rem; }}
  .zone-name {{ font-weight: 600; color: {TEXT}; }}
  .zone-name .new {{ font-size: .7rem; color: {SIGNAL}; border: 1px solid {SIGNAL}66; border-radius: 3px;
                     padding: 0 .3rem; margin-left: .35rem; vertical-align: 2px; font-weight: 500; }}
  .sev {{ font-family: "Chakra Petch"; font-weight: 700; font-size: .8rem; padding: .05rem .45rem;
          border-radius: 3px; color: {INK}; }}
  .zone-nums {{ font-family: "Chakra Petch"; color: {MUTED}; font-size: .9rem; font-variant-numeric: tabular-nums; }}
  .zone-nums b {{ color: {TEXT}; font-size: 1.05rem; }}
  .bar {{ height: 6px; background: {INK}; border-radius: 3px; margin: .35rem 0 .3rem; position: relative; overflow: hidden; }}
  .bar > i {{ position: absolute; inset: 0 auto 0 0; border-radius: 3px; }}
  .bar > u {{ position: absolute; top: 0; bottom: 0; width: 2px; background: {TEXT}; }}
  .tags {{ display: flex; flex-wrap: wrap; gap: .3rem; }}
  .tag {{ font-size: .72rem; color: {MUTED}; border: 1px solid {LINE}; border-radius: 3px; padding: .05rem .35rem; }}
  .tag.need {{ color: {SIGNAL}; border-color: {SIGNAL}44; }}

  /* Tables and feeds */
  table.ops {{ width: 100%; border-collapse: collapse; font-size: .88rem; }}
  table.ops th {{ text-align: left; color: {MUTED}; font-weight: 500; padding: .35rem .4rem; border-bottom: 1px solid {LINE}; }}
  table.ops td {{ padding: .45rem .4rem; border-bottom: 1px solid {LINE}88; color: {TEXT}; vertical-align: top; }}
  table.ops td.num {{ font-family: "Chakra Petch"; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  .match {{ color: {OK}; }} .nomatch {{ color: {MUTED}; }}
  .trace {{ font-size: .82rem; }}
  .trace-row {{ display: grid; grid-template-columns: 4.6rem 1fr auto; gap: .5rem; padding: .3rem 0; border-bottom: 1px dashed {LINE}; }}
  .trace-row .t {{ color: {MUTED}; font-family: "Chakra Petch"; font-variant-numeric: tabular-nums; }}
  .trace-row .who b {{ color: {SIGNAL}; font-weight: 500; }}
  .trace-row .st {{ color: {OK}; font-family: "Chakra Petch"; }}
  .trace-row .st.fail {{ color: {SEVERITY[5]}; }}
  .report {{ border-left: 2px solid {SIGNAL}; padding: .2rem 0 .2rem .7rem; margin-bottom: .7rem; }}
  .report q {{ color: {TEXT}; font-style: italic; }}
  .report .meta {{ color: {MUTED}; font-size: .8rem; margin-top: .25rem; }}
  .brief {{ color: {TEXT}; line-height: 1.6; max-width: 80ch; }}
  .brief li {{ margin: .15rem 0; }}
  .legend {{ display: flex; gap: .9rem; flex-wrap: wrap; font-size: .78rem; color: {MUTED}; margin-top: .5rem; }}
  .legend i {{ display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: .3rem; }}
  .stMarkdown p.empty, .empty {{ color: {MUTED}; font-size: .88rem; }}
  :focus-visible {{ outline: 2px solid {SIGNAL} !important; outline-offset: 2px; }}
</style>
"""
# Markdown ends an HTML block at a blank line, so drop blank lines before injecting.
st.markdown("\n".join(line for line in CSS.splitlines() if line.strip()), unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Controls
# ---------------------------------------------------------------------------
scenarios = load_scenarios()
with st.sidebar:
    st.markdown("### Incident")
    names = [s["name"] for s in scenarios]
    sc = scenarios[names.index(st.selectbox("Scenario", names, label_visibility="collapsed"))]
    st.caption(sc.get("description", ""))
    volunteers = st.number_input("Volunteers available", 0, 1000, sc["available_volunteers"])

    st.markdown("### Planning rules")
    fairness = st.slider("Fairness floor", 0.0, 1.0, 0.6, 0.05,
                         help="Share of volunteers reserved as minimums for every zone, split by severity.")
    diminishing = st.slider("Diminishing returns", 0.0, 0.5, 0.1, 0.05,
                            help="How much less each extra volunteer in the same zone is worth.")
    equity = st.slider("Lift the worst-covered zone", 0.0, 2.0, 0.5, 0.1,
                       help="Weight on raising the lowest coverage across zones.")
    use_cache = st.toggle("Reuse cached plans", value=True)

    st.markdown("### Field reports")
    reports = st.text_area(
        "One report per line. Each becomes a new zone.",
        height=150,
        placeholder="Near Old Market: family stuck under our house, 6 people\n"
                    "Saint Louis School: 80 people outside, no food or water",
    )


@st.cache_resource
def scratch_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="ops-"))


@st.cache_data
def model_metrics():
    try:
        return json.loads(METRICS_PATH.read_text())
    except (OSError, ValueError):
        return None


@st.cache_resource(show_spinner=False)
def ensure_classifier() -> bool:
    """Train the needs classifier once per server if its file is missing (e.g. on a fresh deploy)."""
    from ml.train import ensure_model
    from ml.needs_model import DEFAULT_MODEL_PATH

    if DEFAULT_MODEL_PATH.exists():
        return True
    with st.spinner("First start: downloading disaster messages and training the needs classifier. "
                    "This takes about a minute and only happens once."):
        return ensure_model()


if not ensure_classifier():
    st.warning("The needs classifier could not be trained here, so triage is using keyword rules only. "
               "Everything else works normally.")

supervisor = SupervisorAgent(
    fairness_weight=fairness,
    diminishing_returns=diminishing,
    equity_weight=equity,
    ltm_root=None if use_cache else scratch_dir() / "nocache",
    log_file=scratch_dir() / "supervisor_log.jsonl",
    verbose=False,
)
if not use_cache:
    supervisor.worker.ltm.clear()

try:
    result = supervisor.run_scenario(sc["zones"], int(volunteers), sc.get("response_teams"), reports)
except PipelineError as e:
    st.error(f"Planning stopped: {e}. Check the field reports and settings in the sidebar, then try again.")
    st.stop()

alloc = result["allocation"]
meta = alloc["optimization_metadata"]
zones = {z["id"]: z for z in result["zones"]}
plan = sorted(alloc["allocation_plan"], key=lambda p: (-p["severity"], p["zone_id"]))
teams = result["teams"] or {"assignments": [], "unassigned_teams": []}
deployed = sum(p["assigned_volunteers"] for p in plan)
min_cov = meta["fairness_metrics"].get("min_coverage_pct") or 0
metrics = model_metrics()
ml_on = result.get("triage_method") == "ml+rules"

# ---------------------------------------------------------------------------
# Status bar and readouts
# ---------------------------------------------------------------------------
now = datetime.now(timezone.utc).strftime("%H:%M UTC")
chips = [
    f'<span class="chip ok">Solver <b>{esc(meta["solver_status"])}</b></span>',
    f'<span class="chip">Plan <b>{"from cache" if alloc["source"] == "LTM" else "computed now"}</b></span>',
    f'<span class="chip">Triage <b>{"ML classifier + rules" if ml_on else "keyword rules"}</b></span>',
]
if ml_on and metrics:
    chips.append(f'<span class="chip">Classifier F1 <b>{metrics["model"]["micro_f1"]:.3f}</b></span>')
chips.append(f'<span class="chip">Updated <b>{now}</b></span>')
st.markdown(f"""
<div class="ops-bar" role="banner">
  <div class="ops-title"><span class="live" aria-label="Live"></span>Response Ops Console
      <span class="scn">{esc(sc["name"])}</span></div>
  <div class="chips">{''.join(chips)}</div>
</div>""", unsafe_allow_html=True)

team_total = len(teams["assignments"]) + len(teams["unassigned_teams"])
from_reports = sum(1 for z in zones.values() if z.get("source") == "field_report")
cov_color = SEVERITY[5] if min_cov < 40 else SEVERITY[3] if min_cov < 70 else OK
readouts = [
    (f'{deployed}<span> / {int(volunteers)}</span>', "Volunteers deployed", SIGNAL),
    (f'{min_cov:.0f}<span>%</span>', "Lowest zone coverage", cov_color),
    (f'{len(zones)}', f'Active zones ({from_reports} from reports)' if from_reports else "Active zones", SIGNAL),
    (f'{len(teams["assignments"])}<span> / {team_total}</span>', "Specialist teams dispatched", SIGNAL),
    (f'{meta["solve_time_seconds"] * 1000:.0f}<span> ms</span>', "Optimizer solve time", SIGNAL),
]
st.markdown('<div class="readouts">' + "".join(
    f'<div class="readout-cell" style="--accent:{c}"><div class="readout">{v}</div><div class="readout-label">{esc(l)}</div></div>'
    for v, l, c in readouts) + "</div>", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Map and zone board
# ---------------------------------------------------------------------------
located = [z for z in zones.values() if "latitude" in z and "longitude" in z]
left, right = st.columns([5, 3], gap="medium")

with left, st.container(border=True, height=620):
    st.markdown('<div class="panel-title">Operations map <small>Zones sized and colored by severity. '
                'Arcs show teams leaving the staging area.</small></div>', unsafe_allow_html=True)
    if located:
        lat0 = sum(z["latitude"] for z in located) / len(located)
        lon0 = sum(z["longitude"] for z in located) / len(located)
        span = max(max(z["latitude"] for z in located) - min(z["latitude"] for z in located),
                   max(z["longitude"] for z in located) - min(z["longitude"] for z in located), 0.01)
        zoom = max(3, min(14, math.log2(360 / (span * 1.6))))
        alloc_by_zone = {p["zone_id"]: p for p in plan}
        zone_rows = [{
            "lon": z["longitude"], "lat": z["latitude"],
            "name": z.get("name", z["id"]), "severity": z["severity"],
            "detail": f'{alloc_by_zone[z["id"]]["assigned_volunteers"]} of {alloc_by_zone[z["id"]]["required"]} volunteers',
            "radius": 120 + 110 * z["severity"],
            "fill": hex_rgb(sev_color(z["severity"]), 150),
            "ring": hex_rgb(sev_color(z["severity"]), 255),
        } for z in located]
        arcs = [{
            "from": [lon0, lat0], "to": [zones[a["zone_id"]]["longitude"], zones[a["zone_id"]]["latitude"]],
            "name": f'{a["team_id"]} {a["specialty"]}',
            "severity": zones[a["zone_id"]]["severity"],
            "detail": f'to {zones[a["zone_id"]].get("name", a["zone_id"])}, {a["distance_km"]} km',
            "dest": hex_rgb(sev_color(zones[a["zone_id"]]["severity"])),
        } for a in teams["assignments"] if "latitude" in zones[a["zone_id"]]]
        layers = [
            pdk.Layer("ScatterplotLayer", zone_rows, get_position=["lon", "lat"], get_radius="radius",
                      get_fill_color="fill", get_line_color="ring", stroked=True, line_width_min_pixels=2,
                      radius_min_pixels=8, pickable=True),
            pdk.Layer("ArcLayer", arcs, get_source_position="from", get_target_position="to",
                      get_source_color=hex_rgb(SIGNAL), get_target_color="dest", get_width=3,
                      get_height=0.5, pickable=True),
            pdk.Layer("ScatterplotLayer", [{"lon": lon0, "lat": lat0}], get_position=["lon", "lat"],
                      get_radius=90, radius_min_pixels=5, get_fill_color=hex_rgb(SIGNAL)),
            pdk.Layer("TextLayer", zone_rows, get_position=["lon", "lat"], get_text="name", get_size=13,
                      get_color=hex_rgb(TEXT), get_pixel_offset=[0, -24], font_weight=600,
                      background=True, get_background_color=hex_rgb(INK, 200), background_padding=[4, 2]),
        ]
        st.pydeck_chart(pdk.Deck(
            layers=layers,
            initial_view_state=pdk.ViewState(latitude=lat0, longitude=lon0, zoom=zoom, pitch=40, bearing=-12),
            map_style="https://basemaps.cartocdn.com/gl/dark-matter-nolabels-gl-style/style.json",
            tooltip={"html": "<b>{name}</b><br/>Severity {severity}<br/>{detail}",
                     "style": {"backgroundColor": PANEL, "color": TEXT, "fontFamily": "IBM Plex Sans"}},
        ), height=470)
        legend = "".join(f'<span><i style="background:{c}"></i>Severity {s}</span>' for s, c in SEVERITY.items())
        legend += f'<span><i style="background:{SIGNAL}"></i>Staging area</span>'
        unmapped = len(zones) - len(located)
        if unmapped:
            legend += f'<span>{unmapped} zone{"s" if unmapped > 1 else ""} without coordinates not shown</span>'
        st.markdown(f'<div class="legend">{legend}</div>', unsafe_allow_html=True)
    else:
        st.markdown('<p class="empty">No zones have coordinates yet. Add "(lat, lon)" to a field report to place it on the map.</p>',
                    unsafe_allow_html=True)

with right, st.container(border=True, height=620):
    st.markdown('<div class="panel-title">Zone board <small>Coverage of each request. '
                'The white tick marks the fairness minimum.</small></div>', unsafe_allow_html=True)
    rows = []
    for p in plan:
        z = zones[p["zone_id"]]
        need = p["required"] or 0
        pct = min(100, p["coverage_pct"]) if need else 0
        floor_pct = min(100, p["fairness_floor"] / need * 100) if need else 0
        color = sev_color(p["severity"])
        new = '<span class="new">report</span>' if z.get("source") == "field_report" else ""
        skills = "".join(f'<span class="tag">{esc(s)}</span>' for s in z.get("required_skills", []))
        needs = "".join(f'<span class="tag need">{esc(n.replace("_", " "))}</span>'
                        for n, _ in sorted(z.get("predicted_needs", {}).items(), key=lambda kv: -kv[1])[:4])
        floor_tick = f'<u style="left:{floor_pct:.1f}%"></u>' if p["fairness_floor"] else ""
        rows.append(f"""
<div class="zone">
  <div class="zone-top">
    <span class="zone-name">{esc(z.get("name", z["id"]))}{new}</span>
    <span class="sev" style="background:{color}">Severity {p["severity"]}</span>
  </div>
  <div class="bar" role="img" aria-label="{pct:.0f}% covered"><i style="width:{pct:.1f}%;background:{color}"></i>{floor_tick}</div>
  <div class="zone-top">
    <span class="zone-nums"><b>{p["assigned_volunteers"]}</b> of {need} volunteers</span>
    <span class="zone-nums">{pct:.0f}%</span>
  </div>
  <div class="tags" style="margin-top:.35rem">{needs}{skills}</div>
</div>""")
    st.markdown("".join(rows), unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Dispatch, triage, agent trace
# ---------------------------------------------------------------------------
c1, c2, c3 = st.columns([4, 4, 3], gap="medium")

with c1, st.container(border=True, height=330):
    st.markdown('<div class="panel-title">Team dispatch <small>Matched on skill and distance</small></div>',
                unsafe_allow_html=True)
    if teams["assignments"]:
        body = "".join(
            f'<tr><td><b>{esc(a["team_id"])}</b> {esc(a["specialty"])}</td>'
            f'<td>{esc(zones[a["zone_id"]].get("name", a["zone_id"]))}</td>'
            f'<td class="{"match" if a["skill_match"] else "nomatch"}">{"Specialty match" if a["skill_match"] else "General support"}</td>'
            f'<td class="num">{a["distance_km"]} km</td></tr>'
            for a in teams["assignments"])
        reserve = (f'<p class="empty" style="margin-top:.6rem">In reserve: {esc(", ".join(teams["unassigned_teams"]))}</p>'
                   if teams["unassigned_teams"] else "")
        st.markdown(f'<table class="ops"><tr><th>Team</th><th>Sent to</th><th>Fit</th><th>Distance</th></tr>{body}</table>{reserve}',
                    unsafe_allow_html=True)
    else:
        st.markdown('<p class="empty">This scenario has no specialist teams to dispatch.</p>', unsafe_allow_html=True)

with c2, st.container(border=True, height=330):
    st.markdown('<div class="panel-title">Triage feed <small>What the classifier read in each report</small></div>',
                unsafe_allow_html=True)
    field = [z for z in zones.values() if z.get("source") == "field_report"]
    if field:
        items = []
        for z in field:
            needs = ", ".join(f'{n.replace("_", " ")} {p:.0%}' for n, p in
                              sorted(z.get("predicted_needs", {}).items(), key=lambda kv: -kv[1])) or "no clear need detected"
            items.append(f'<div class="report"><q>{esc(z["report_text"])}</q>'
                         f'<div class="meta">{esc(z["name"])}: severity {z["severity"]}. '
                         f'Needs: {esc(needs)}</div></div>')
        st.markdown("".join(items), unsafe_allow_html=True)
    else:
        st.markdown('<p class="empty">No field reports yet. Paste one per line in the sidebar. Each becomes a '
                    'zone, with its needs predicted by the classifier.</p>', unsafe_allow_html=True)

with c3, st.container(border=True, height=330):
    st.markdown('<div class="panel-title">Agent trace <small>Messages this run</small></div>', unsafe_allow_html=True)
    agent_names = {"Worker_Triage": "Triage", "Worker_Disaster": "Allocation", "Worker_Logistics": "Logistics"}
    lines = []
    for e in supervisor.trace:
        t = e["time"][11:19]
        if e["type"] == "task_assignment":
            who = (f'Supervisor sent <b>{esc((e["task"] or "").replace("_", " "))}</b> '
                   f'to {esc(agent_names.get(e["recipient"], e["recipient"]))}')
            status = '<span class="st">sent</span>'
        else:
            who = f'{esc(agent_names.get(e["sender"], e["sender"]))} reported back'
            ok = e["status"] == "SUCCESS"
            status = f'<span class="st{"" if ok else " fail"}">{"done" if ok else "failed"}</span>'
        lines.append(f'<div class="trace-row"><span class="t">{t}</span><span class="who">{who}</span>{status}</div>')
    st.markdown(f'<div class="trace">{"".join(lines)}</div>', unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Briefing
# ---------------------------------------------------------------------------
with st.container(border=True):
    st.markdown('<div class="panel-title">Coordinator briefing</div>', unsafe_allow_html=True)
    out, in_list = [], False
    for line in result["explanation"].splitlines():
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{esc(line[2:])}</li>")
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<p>{esc(line)}</p>")
    if in_list:
        out.append("</ul>")
    st.markdown(f'<div class="brief">{"".join(out)}</div>', unsafe_allow_html=True)
