from optimization.team_assigner import TeamAssigner
from .worker_base import AbstractWorkerAgent


class LogisticsWorker(AbstractWorkerAgent):
    """Sends specialist response teams to the zones that need their skills."""

    def __init__(self, agent_id: str, supervisor_id: str, distance_weight: float = 0.05, **kwargs):
        super().__init__(agent_id, supervisor_id, **kwargs)
        self.assigner = TeamAssigner(distance_weight=distance_weight)

    def process_task(self, task_data: dict) -> dict:
        return self.assigner.assign(task_data.get("zones", []), task_data.get("teams", []))
