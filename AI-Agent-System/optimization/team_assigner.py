"""
Response-team assignment: match specialist teams to zones by skill and distance.

Each team goes to at most one zone. Score of sending team t to zone z:
    severity_z * fit(t, z) - distance_weight * km(t, z)
where fit is the zone's skill_strength for the team's specialty (or 1.0 if the
zone lists it in required_skills without strengths), and generalist_value when
the zone does not need that specialty.
A team is only sent if the score is positive, so far-away or unneeded teams stay
in reserve.
"""

import math
from typing import Dict, List, Optional

from pulp import LpProblem, LpMaximize, LpVariable, LpBinary, LpStatus, LpStatusOptimal, lpSum, value, PULP_CBC_CMD

from .volunteer_allocator import AllocationError


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class TeamAssigner:
    def __init__(self, distance_weight: float = 0.05, generalist_value: float = 0.25):
        self.distance_weight = distance_weight
        self.generalist_value = generalist_value

    @staticmethod
    def _staging_point(zones: List[Dict]) -> Optional[tuple]:
        located = [z for z in zones if "latitude" in z and "longitude" in z]
        if not located:
            return None
        return (
            sum(z["latitude"] for z in located) / len(located),
            sum(z["longitude"] for z in located) / len(located),
        )

    def assign(self, zones: List[Dict], teams: List[Dict]) -> Dict:
        """
        Args:
            zones: dicts with id, severity, optional required_skills, latitude, longitude.
            teams: dicts with team_id, specialty, capacity, optional latitude/longitude
                (teams without a location are assumed to start at the zones' centroid).
        """
        if not zones or not teams:
            return {"assignments": [], "unassigned_teams": [t["team_id"] for t in teams]}

        staging = self._staging_point(zones)
        score, distance = {}, {}
        for t in teams:
            t_loc = (t["latitude"], t["longitude"]) if "latitude" in t and "longitude" in t else staging
            for z in zones:
                km = 0.0
                if t_loc and "latitude" in z and "longitude" in z:
                    km = haversine_km(t_loc[0], t_loc[1], z["latitude"], z["longitude"])
                spec = t["specialty"]
                if spec in z.get("skill_strength", {}):
                    fit = max(z["skill_strength"][spec], self.generalist_value)
                elif spec in z.get("required_skills", []):
                    fit = 1.0
                else:
                    fit = self.generalist_value
                score[t["team_id"], z["id"]] = z["severity"] * fit - self.distance_weight * km
                distance[t["team_id"], z["id"]] = km

        prob = LpProblem("Team_Assignment", LpMaximize)
        a = {
            key: LpVariable(f"a_{i}", cat=LpBinary)
            for i, key in enumerate(score)
        }
        prob += lpSum(score[k] * a[k] for k in a)
        for t in teams:
            prob += lpSum(a[t["team_id"], z["id"]] for z in zones) <= 1
        for k in a:
            if score[k] <= 0:
                prob += a[k] == 0
        prob.solve(PULP_CBC_CMD(msg=0))
        if prob.status != LpStatusOptimal:
            raise AllocationError(f"Team assignment failed (status: {LpStatus[prob.status]})")

        teams_by_id = {t["team_id"]: t for t in teams}
        zones_by_id = {z["id"]: z for z in zones}
        assignments, used = [], set()
        for (tid, zid), var in a.items():
            if value(var) > 0.5:
                used.add(tid)
                assignments.append({
                    "team_id": tid,
                    "specialty": teams_by_id[tid]["specialty"],
                    "members": teams_by_id[tid].get("capacity"),
                    "zone_id": zid,
                    "skill_match": teams_by_id[tid]["specialty"] in zones_by_id[zid].get("required_skills", []),
                    "distance_km": round(distance[tid, zid], 1),
                })
        assignments.sort(key=lambda r: r["team_id"])
        return {
            "assignments": assignments,
            "unassigned_teams": [t["team_id"] for t in teams if t["team_id"] not in used],
        }
