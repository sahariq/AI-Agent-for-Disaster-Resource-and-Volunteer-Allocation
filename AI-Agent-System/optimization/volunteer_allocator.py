"""
Volunteer Allocation Optimizer

Integer program that allocates volunteers across disaster zones.

Objective (maximised):
    sum_z sum_k  severity_z * decay^k * y_zk            severity impact with diminishing returns
  + equity_weight * W * t                                 lift the worst-served zone's coverage
  - reassignment_penalty * sum_z |x_z - previous_z|       stability when re-planning

where x_z = sum_k y_zk is the (integer) number of volunteers sent to zone z,
t <= x_z / required_z for every zone with a requirement, and W rescales t into
the same units as the severity term.

Constraints: total volunteer budget, per-zone capacity, resource coupling,
and fairness floors (proportional to severity) that are always kept feasible.
"""

import math
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional

from pulp import (
    LpProblem,
    LpMaximize,
    LpVariable,
    LpInteger,
    LpContinuous,
    LpStatus,
    LpStatusOptimal,
    lpSum,
    value,
    PULP_CBC_CMD,
)


class AllocationError(Exception):
    """Raised when inputs are invalid or the solver finds no optimal plan."""


class VolunteerAllocator:
    """
    Optimizes volunteer allocation across disaster zones using integer programming.

    Args:
        fairness_weight: Share of volunteers (0-1) reserved as per-zone minimums,
            split in proportion to severity. Values above 1 are treated as 1.
        diminishing_returns: 0-1. Each extra volunteer in a zone is worth this much
            less than the previous one (0 = every volunteer counts the same).
        equity_weight: >= 0. How strongly to raise the coverage (allocated/required)
            of the worst-served zone (0 = off).
        reassignment_penalty: >= 0. Cost per volunteer moved relative to
            `previous_allocation` when re-planning.
    """

    MODEL_VERSION = "0.3.0"

    def __init__(
        self,
        fairness_weight: float = 0.0,
        diminishing_returns: float = 0.0,
        equity_weight: float = 0.0,
        reassignment_penalty: float = 0.0,
    ):
        if fairness_weight < 0:
            raise ValueError("fairness_weight must be >= 0")
        if not 0 <= diminishing_returns < 1:
            raise ValueError("diminishing_returns must be in [0, 1)")
        if equity_weight < 0 or reassignment_penalty < 0:
            raise ValueError("equity_weight and reassignment_penalty must be >= 0")
        self.fairness_weight = fairness_weight
        self.diminishing_returns = diminishing_returns
        self.equity_weight = equity_weight
        self.reassignment_penalty = reassignment_penalty
        self.model_version = self.MODEL_VERSION

    # ------------------------------------------------------------------
    # Input handling
    # ------------------------------------------------------------------
    @staticmethod
    def _validate(zones: List[Dict], total_volunteers: int) -> None:
        if not isinstance(total_volunteers, int) or total_volunteers < 0:
            raise AllocationError(f"total_volunteers must be a non-negative integer, got {total_volunteers!r}")
        seen = set()
        for zone in zones:
            zid = zone.get("id")
            if zid is None:
                raise AllocationError(f"zone is missing an 'id': {zone}")
            if zid in seen:
                raise AllocationError(f"duplicate zone id {zid!r}")
            seen.add(zid)
            sev = zone.get("severity")
            if not isinstance(sev, (int, float)) or sev < 0:
                raise AllocationError(f"zone {zid!r} needs a non-negative numeric 'severity', got {sev!r}")
            for key in ("required_volunteers", "capacity", "resources_available"):
                if key in zone and (not isinstance(zone[key], (int, float)) or zone[key] < 0):
                    raise AllocationError(f"zone {zid!r} has invalid {key}={zone[key]!r}")
            ratio = zone.get("min_resources_per_volunteer")
            if ratio is not None and (not isinstance(ratio, (int, float)) or ratio < 0):
                raise AllocationError(f"zone {zid!r} has invalid min_resources_per_volunteer={ratio!r}")

    @staticmethod
    def _upper_bound(zone: Dict, total_volunteers: int) -> int:
        """Most volunteers a zone can usefully take (capacity, resources, budget)."""
        ub = zone.get("capacity", zone.get("required_volunteers", total_volunteers))
        ratio = zone.get("min_resources_per_volunteer")
        if ratio and "resources_available" in zone:
            ub = min(ub, zone["resources_available"] / ratio)
        return max(0, min(int(math.floor(ub)), total_volunteers))

    def _fairness_floors(self, zones: List[Dict], ubs: Dict[str, int], total: int):
        """
        Per-zone minimums proportional to severity. Always feasible: each floor is
        capped at the zone's upper bound, and floors are scaled down if together
        they exceed the budget. Returns (floors, relaxed_flag).
        """
        floors = {z["id"]: 0 for z in zones}
        weight = min(self.fairness_weight, 1.0)
        total_severity = sum(z["severity"] for z in zones)
        if weight <= 0 or total_severity <= 0 or total == 0:
            return floors, False

        reserved = total * weight
        relaxed = self.fairness_weight > 1.0
        for z in zones:
            ideal = math.floor(z["severity"] / total_severity * reserved)
            floors[z["id"]] = min(ideal, ubs[z["id"]])
            if floors[z["id"]] < ideal:
                relaxed = True

        # Integer flooring keeps sum <= reserved <= total, so no scaling is needed
        # in practice; guard anyway.
        while sum(floors.values()) > total:
            relaxed = True
            biggest = max(floors, key=floors.get)
            floors[biggest] -= 1
        return floors, relaxed

    # ------------------------------------------------------------------
    # Solve
    # ------------------------------------------------------------------
    def allocate(
        self,
        zones: List[Dict],
        total_volunteers: int,
        previous_allocation: Optional[Dict[str, int]] = None,
    ) -> Dict:
        """
        Solve the allocation problem.

        Args:
            zones: dicts with id, severity and optionally required_volunteers,
                capacity, resources_available, min_resources_per_volunteer.
            total_volunteers: volunteers available.
            previous_allocation: {zone_id: volunteers} from the last plan. When
                given with reassignment_penalty > 0, moving volunteers costs.

        Raises:
            AllocationError: invalid inputs, or the solver did not reach optimality.
        """
        self._validate(zones, total_volunteers)
        start_time = time.time()

        prob = LpProblem("Disaster_Volunteer_Allocation", LpMaximize)
        ubs = {z["id"]: self._upper_bound(z, total_volunteers) for z in zones}
        floors, fairness_relaxed = self._fairness_floors(zones, ubs, total_volunteers)

        x = {
            zid: LpVariable(f"x_{i}", lowBound=floors[zid], upBound=ubs[zid], cat=LpInteger)
            for i, zid in enumerate(ubs)
        }

        # Diminishing returns: split x_z into unit tranches with decaying value.
        decay = 1.0 - self.diminishing_returns
        objective_terms = []
        for i, z in enumerate(zones):
            zid = z["id"]
            if decay == 1.0:
                objective_terms.append(z["severity"] * x[zid])
                continue
            tranches = [
                LpVariable(f"y_{i}_{k}", lowBound=0, upBound=1, cat=LpContinuous)
                for k in range(ubs[zid])
            ]
            prob += x[zid] == lpSum(tranches), f"Tranches_{i}"
            objective_terms += [z["severity"] * decay ** k * y for k, y in enumerate(tranches)]

        # Equity: raise the minimum coverage across zones that state a requirement.
        needy = [z for z in zones if z.get("required_volunteers", 0) > 0]
        if self.equity_weight > 0 and needy:
            t = LpVariable("min_coverage", lowBound=0, upBound=1)
            for i, z in enumerate(needy):
                prob += t * z["required_volunteers"] <= x[z["id"]], f"Coverage_{i}"
            scale = max(z["severity"] for z in zones) * sum(z["required_volunteers"] for z in needy) / len(needy)
            objective_terms.append(self.equity_weight * scale * t)

        # Stability: penalise moving volunteers relative to the previous plan.
        if previous_allocation and self.reassignment_penalty > 0:
            for i, zid in enumerate(ubs):
                prev = previous_allocation.get(zid, 0)
                d = LpVariable(f"moved_{i}", lowBound=0)
                prob += d >= x[zid] - prev, f"MoveUp_{i}"
                prob += d >= prev - x[zid], f"MoveDown_{i}"
                objective_terms.append(-self.reassignment_penalty * d)

        prob += lpSum(objective_terms), "Objective"
        prob += lpSum(x.values()) <= total_volunteers, "Total_Volunteer_Budget"

        if zones:
            prob.solve(PULP_CBC_CMD(msg=0))
            if prob.status != LpStatusOptimal:
                raise AllocationError(f"Solver did not find an optimal plan (status: {LpStatus[prob.status]})")
        solve_time = time.time() - start_time

        # ------------------------------------------------------------------
        # Results
        # ------------------------------------------------------------------
        allocation_plan = []
        for z in zones:
            zid = z["id"]
            allocated = int(round(value(x[zid]) or 0))
            required = z.get("required_volunteers", 0)
            ratio = z.get("min_resources_per_volunteer")
            resources_used = allocated * ratio if ratio is not None else None
            allocation_plan.append({
                "zone_id": zid,
                "severity": z["severity"],
                "required": required,
                "capacity": z.get("capacity"),
                "max_usable": ubs[zid],
                "fairness_floor": floors[zid],
                "allocated": allocated,
                "satisfaction_pct": round(allocated / required * 100, 1) if required else 0,
                "capacity_used_pct": round(allocated / z["capacity"] * 100, 1) if z.get("capacity") else None,
                "resources_used": round(resources_used, 1) if resources_used is not None else None,
                "resources_used_pct": (
                    round(resources_used / z["resources_available"] * 100, 1)
                    if resources_used is not None and z.get("resources_available") else None
                ),
            })

        allocations = [a["allocated"] for a in allocation_plan]
        total_allocated = sum(allocations)
        n = len(allocations)
        mean = total_allocated / n if n else 0
        variance = sum((a - mean) ** 2 for a in allocations) / n if n else 0
        std = variance ** 0.5
        coverages = [a["allocated"] / a["required"] for a in allocation_plan if a["required"]]

        return {
            "allocation_plan": allocation_plan,
            "remaining_volunteers": total_volunteers - total_allocated,
            "objective_value": round(value(prob.objective) or 0, 2) if zones else 0,
            "solve_time_seconds": round(solve_time, 4),
            "model_type": "Integer Program",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "fairness_weight": self.fairness_weight,
            "fairness_relaxed": fairness_relaxed,
            "fairness_metrics": {
                "mean_allocation": round(mean, 2),
                "variance": round(variance, 2),
                "std_deviation": round(std, 2),
                "coefficient_of_variation": round(std / mean * 100, 2) if mean > 0 else 0,
                "min_coverage_pct": round(min(coverages) * 100, 1) if coverages else None,
            },
            "volunteers_moved": (
                sum(abs(a["allocated"] - previous_allocation.get(a["zone_id"], 0)) for a in allocation_plan)
                if previous_allocation else None
            ),
            "solver_status": LpStatus[prob.status] if zones else "Optimal",
        }

    def get_model_info(self) -> Dict:
        return {
            "version": self.model_version,
            "fairness_weight": self.fairness_weight,
            "diminishing_returns": self.diminishing_returns,
            "equity_weight": self.equity_weight,
            "reassignment_penalty": self.reassignment_penalty,
            "features": {
                "severity_optimization": True,
                "capacity_constraints": True,
                "resource_coupling": True,
                "fairness_penalty": self.fairness_weight > 0,
                "diminishing_returns": self.diminishing_returns > 0,
                "max_min_equity": self.equity_weight > 0,
                "stable_replanning": self.reassignment_penalty > 0,
                "integer_variables": True,
            },
        }
