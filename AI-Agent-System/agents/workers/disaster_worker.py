# agents/workers/disaster_worker.py
import json
from typing import Optional

from optimization.volunteer_allocator import VolunteerAllocator
from .worker_base import AbstractWorkerAgent


class DisasterAllocationWorker(AbstractWorkerAgent):
    """
    Allocates volunteers to disaster zones with the integer-programming optimizer.
    Results are cached in LTM, keyed by the task and every optimizer setting.
    """

    def __init__(
        self,
        agent_id: str,
        supervisor_id: str,
        fairness_weight: float = 0.6,
        diminishing_returns: float = 0.0,
        equity_weight: float = 0.0,
        reassignment_penalty: float = 0.0,
        **kwargs,
    ):
        super().__init__(agent_id, supervisor_id, **kwargs)
        self.optimizer = VolunteerAllocator(
            fairness_weight=fairness_weight,
            diminishing_returns=diminishing_returns,
            equity_weight=equity_weight,
            reassignment_penalty=reassignment_penalty,
        )
        self.log(f"Initialized with optimization engine ({self._settings()})")

    def _settings(self) -> str:
        o = self.optimizer
        return (
            f"fairness_weight={o.fairness_weight}, diminishing_returns={o.diminishing_returns}, "
            f"equity_weight={o.equity_weight}, reassignment_penalty={o.reassignment_penalty}"
        )

    def _cache_key(self, task_data: dict) -> str:
        info = self.optimizer.get_model_info()
        return json.dumps({**task_data, "model": info}, sort_keys=True, default=str)

    def process_task(self, task_data: dict) -> dict:
        key = self._cache_key(task_data)
        cached = self.read_from_ltm(key)
        if cached:
            self.log("Retrieved cached result from LTM.")
            return {"source": "LTM", **cached}

        self.log("Computing optimal allocation plan...")
        zones = task_data.get("zones", [])
        previous: Optional[dict] = task_data.get("previous_allocation")
        result = self.optimizer.allocate(zones, task_data.get("available_volunteers", 0), previous)

        plan = [
            {
                "zone_id": a["zone_id"],
                "assigned_volunteers": a["allocated"],
                "required": a["required"],
                "coverage_pct": a["satisfaction_pct"],
                "fairness_floor": a["fairness_floor"],
                "max_usable": a["max_usable"],
                "severity": a["severity"],
            }
            for a in result["allocation_plan"]
        ]
        out = {
            "allocation_plan": plan,
            "remaining_volunteers": result["remaining_volunteers"],
            "timestamp": result["timestamp"],
            "optimization_metadata": {
                "objective_value": result["objective_value"],
                "solve_time_seconds": result["solve_time_seconds"],
                "model_type": result["model_type"],
                "solver_status": result["solver_status"],
                "fairness_weight": result["fairness_weight"],
                "fairness_relaxed": result["fairness_relaxed"],
                "fairness_metrics": result["fairness_metrics"],
                "volunteers_moved": result["volunteers_moved"],
            },
        }
        self.write_to_ltm(key, out)
        return {"source": "LIVE", **out}
