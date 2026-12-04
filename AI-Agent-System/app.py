"""
Streamlit dashboard for the disaster-response pipeline.

Run from the AI-Agent-System folder:
    streamlit run app.py
"""

import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

from agents.supervisor.supervisor import PipelineError, SupervisorAgent
from main import load_scenarios

st.set_page_config(page_title="Disaster Volunteer Allocation", layout="wide")
st.title("Disaster volunteer allocation")

scenarios = load_scenarios()

with st.sidebar:
    st.header("Scenario")
    names = [s["name"] for s in scenarios]
    sc = scenarios[names.index(st.selectbox("Disaster", names))]
    volunteers = st.number_input("Available volunteers", 0, 1000, sc["available_volunteers"])

    st.header("Planning rules")
    fairness = st.slider("Fairness floor", 0.0, 1.0, 0.6, 0.05,
                         help="Share of volunteers reserved as minimums for every zone, split by severity.")
    diminishing = st.slider("Diminishing returns", 0.0, 0.5, 0.1, 0.05,
                            help="How much less each extra volunteer in the same zone is worth.")
    equity = st.slider("Help the worst-covered zone", 0.0, 2.0, 0.5, 0.1,
                       help="Weight on raising the lowest coverage across zones.")
    use_cache = st.checkbox("Reuse cached plans", value=True)

    st.header("Field reports")
    reports = st.text_area(
        "One report per line; each becomes a new zone",
        placeholder="Bridge collapsed near Sector 4, ~20 injured, gas leak reported",
    )


@st.cache_resource
def _scratch_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="dva-"))


supervisor = SupervisorAgent(
    fairness_weight=fairness,
    diminishing_returns=diminishing,
    equity_weight=equity,
    ltm_root=None if use_cache else _scratch_dir() / "nocache",
    log_file=_scratch_dir() / "supervisor_log.jsonl",
    verbose=False,
)
if not use_cache:
    supervisor.worker.ltm.clear()

try:
    result = supervisor.run_scenario(sc["zones"], int(volunteers), sc.get("response_teams"), reports)
except PipelineError as e:
    st.error(str(e))
    st.stop()

alloc = result["allocation"]
meta = alloc["optimization_metadata"]
zones = {z["id"]: z for z in result["zones"]}

c1, c2, c3, c4 = st.columns(4)
deployed = sum(p["assigned_volunteers"] for p in alloc["allocation_plan"])
c1.metric("Deployed", f"{deployed} / {int(volunteers)}")
c2.metric("Lowest zone coverage", f"{meta['fairness_metrics']['min_coverage_pct'] or 0:.0f}%")
c3.metric("Zones", len(zones))
c4.metric("Solve time", f"{meta['solve_time_seconds'] * 1000:.0f} ms", help=f"Source: {alloc['source']}")

left, right = st.columns([3, 2])
with left:
    st.subheader("Allocation")
    df = pd.DataFrame([
        {
            "Zone": zones[p["zone_id"]].get("name", p["zone_id"]),
            "Severity": p["severity"],
            "Assigned": p["assigned_volunteers"],
            "Needed": p["required"],
            "Coverage": min(p["coverage_pct"], 100) / 100,
            "Fairness floor": p["fairness_floor"],
            "Skills needed": ", ".join(zones[p["zone_id"]].get("required_skills", [])),
            "Predicted needs": ", ".join(
                n.replace("_", " ") for n, _ in sorted(
                    zones[p["zone_id"]].get("predicted_needs", {}).items(), key=lambda kv: -kv[1]
                )
            ),
        }
        for p in alloc["allocation_plan"]
    ]).sort_values("Severity", ascending=False)
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        column_config={"Coverage": st.column_config.ProgressColumn("Coverage", format="percent", min_value=0, max_value=1)},
    )

    if result["teams"]:
        st.subheader("Response teams")
        st.dataframe(pd.DataFrame(result["teams"]["assignments"]), hide_index=True, width="stretch")

    method = result.get("triage_method", "rules")
    if method == "ml+rules":
        st.caption("Needs predicted by the trained classifier (see ml/artifacts/metrics.json), combined with keyword rules.")
    else:
        st.caption("No trained classifier found; triage used keyword rules only. Run `python -m ml.train` to train it.")
    if result["triage_notes"]:
        st.caption("Estimated by triage: " + "; ".join(
            f"{n['zone_id']}: {', '.join(n['estimated'])}" for n in result["triage_notes"]
        ))

with right:
    st.subheader("Map")
    pts = pd.DataFrame([
        {"lat": z["latitude"], "lon": z["longitude"], "size": 40 + 40 * z["severity"]}
        for z in zones.values() if "latitude" in z and "longitude" in z
    ])
    if not pts.empty:
        st.map(pts, latitude="lat", longitude="lon", size="size")
    else:
        st.info("No zone coordinates to show.")

st.subheader("Summary")
st.text(result["explanation"])
