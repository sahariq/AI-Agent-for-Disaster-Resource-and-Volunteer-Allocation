"""
Plain-language summary of a plan for coordinators. Template-based; runs locally.
"""

from typing import Dict, List


def explain_plan(zones: List[Dict], allocation: Dict, teams: Dict = None, available: int = None) -> str:
    names = {z["id"]: z.get("name", z["id"]) for z in zones}
    plan = sorted(allocation["allocation_plan"], key=lambda p: -p["severity"])
    meta = allocation.get("optimization_metadata", {})
    lines = []

    total = sum(p["assigned_volunteers"] for p in plan)
    if available is not None:
        lines.append(f"{total} of {available} volunteers are deployed across {len(plan)} zones.")

    for p in plan:
        name = names.get(p["zone_id"], p["zone_id"])
        need = p.get("required") or 0
        line = f"- {name} (severity {p['severity']}): {p['assigned_volunteers']}"
        line += f" of {need} needed ({p.get('coverage_pct', 0):.0f}%)." if need else " volunteers."
        reasons = []
        if need and p["assigned_volunteers"] < need and p.get("max_usable") is not None and p["max_usable"] < need:
            reasons.append(f"it can only use {p['max_usable']} because of capacity or supplies")
        if p.get("fairness_floor"):
            reasons.append(f"guaranteed at least {p['fairness_floor']} by the fairness rule")
        if reasons:
            line = line[:-1] + "; " + " and ".join(reasons) + "."
        lines.append(line)

    if allocation.get("remaining_volunteers"):
        lines.append(
            f"{allocation['remaining_volunteers']} volunteers are held in reserve: no zone can take more "
            "(capacity or supply limits)."
        )
    fm = meta.get("fairness_metrics", {})
    if fm.get("min_coverage_pct") is not None:
        lines.append(f"The least-covered zone has {fm['min_coverage_pct']:.0f}% of the volunteers it asked for.")
    if meta.get("fairness_relaxed"):
        lines.append("Note: some fairness minimums were lowered because those zones cannot take that many volunteers.")
    if meta.get("volunteers_moved") is not None:
        lines.append(f"Compared with the previous plan, {meta['volunteers_moved']} volunteer moves are needed.")

    if teams and teams.get("assignments"):
        lines.append("Response teams:")
        for a in teams["assignments"]:
            fit = "specialty match" if a["skill_match"] else "general support"
            lines.append(f"- {a['team_id']} ({a['specialty']}) -> {names.get(a['zone_id'], a['zone_id'])}, {fit}, {a['distance_km']} km")
        if teams.get("unassigned_teams"):
            lines.append(f"Teams in reserve: {', '.join(teams['unassigned_teams'])}.")
    return "\n".join(lines)
