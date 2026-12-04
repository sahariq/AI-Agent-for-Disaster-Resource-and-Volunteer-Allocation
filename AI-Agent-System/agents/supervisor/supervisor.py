# agents/supervisor/supervisor.py
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from agents.workers.disaster_worker import DisasterAllocationWorker
from agents.workers.logistics_worker import LogisticsWorker
from agents.workers.triage_worker import TriageWorker
from agents.workers.worker_base import AbstractWorkerAgent
from communication import protocol
from communication.models import Message, Task
from .explain import explain_plan

DEFAULT_LOG = Path(__file__).resolve().parents[2] / "supervisor_log.jsonl"


class PipelineError(RuntimeError):
    pass


class SupervisorAgent:
    """
    Runs the response pipeline:  Triage -> Allocation -> Logistics.

    Each step is a task_assignment message to a worker; the worker answers with a
    completion_report delivered straight back to `receive_report`. Every message
    is appended to a JSONL log.
    """

    def __init__(
        self,
        fairness_weight: float = 0.6,
        diminishing_returns: float = 0.1,
        equity_weight: float = 0.5,
        reassignment_penalty: float = 1.0,
        ltm_root: Optional[Path] = None,
        log_file: Optional[Path] = None,
        verbose: bool = True,
    ):
        self.id = "Supervisor_Main"
        self.verbose = verbose
        self.log_file = Path(log_file or DEFAULT_LOG)
        self._reports: Dict[str, dict] = {}
        self.trace: List[dict] = []  # message trace for the current run (for UIs)
        common = dict(ltm_root=ltm_root, outbox=self.receive_report, verbose=verbose)
        self.triage = TriageWorker("Worker_Triage", self.id, **common)
        self.worker = DisasterAllocationWorker(
            "Worker_Disaster",
            self.id,
            fairness_weight=fairness_weight,
            diminishing_returns=diminishing_returns,
            equity_weight=equity_weight,
            reassignment_penalty=reassignment_penalty,
            **common,
        )
        self.logistics = LogisticsWorker("Worker_Logistics", self.id, **common)

    def _say(self, text: str) -> None:
        if self.verbose:
            print(f"[{self.id}] {text}")

    # ------------------------------------------------------------------
    # Messaging
    # ------------------------------------------------------------------
    def dispatch(self, worker: AbstractWorkerAgent, task_name: str, parameters: dict) -> dict:
        """Send one task to a worker and return the results of its report."""
        msg = Message.new(
            sender=self.id,
            recipient=worker.id,
            msg_type=protocol.TASK_ASSIGNMENT,
            task=Task(name=task_name, priority=1, parameters=parameters),
        )
        self._say(f"Sending '{task_name}' to {worker.id}...")
        self._log("task_assignment", msg.model_dump())
        worker.handle_incoming_message(msg.model_dump_json())

        report = self._reports.pop(msg.message_id, None)
        if report is None:
            raise PipelineError(f"{worker.id} sent no report for {task_name}")
        if report["status"] != "SUCCESS":
            raise PipelineError(f"{worker.id} failed '{task_name}': {report['results'].get('error')}")
        return report["results"]

    def receive_report(self, message_obj: dict) -> None:
        self._log("completion_report", message_obj)
        self._reports[message_obj["related_message_id"]] = message_obj

    def _log(self, msg_type: str, content: dict) -> None:
        entry = {"time": datetime.now(timezone.utc).isoformat(), "type": msg_type, "data": content}
        self.trace.append({
            "time": entry["time"],
            "type": msg_type,
            "sender": content.get("sender"),
            "recipient": content.get("recipient"),
            "task": (content.get("task") or {}).get("name"),
            "status": content.get("status"),
        })
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str) + "\n")

    # ------------------------------------------------------------------
    # Pipeline
    # ------------------------------------------------------------------
    def run_scenario(
        self,
        zones: List[dict],
        available_volunteers: int,
        teams: Optional[List[dict]] = None,
        field_reports: str = "",
        previous_allocation: Optional[Dict[str, int]] = None,
    ) -> dict:
        teams = teams or []
        self.trace = []
        triaged = self.dispatch(self.triage, protocol.TRIAGE_ZONES, {
            "zones": zones,
            "field_reports": field_reports,
            "specialties": sorted({t["specialty"] for t in teams}) or None,
        })
        zones = triaged["zones"]

        params = {"zones": zones, "available_volunteers": available_volunteers}
        if previous_allocation:
            params["previous_allocation"] = previous_allocation
        allocation = self.dispatch(self.worker, protocol.ALLOCATE_RESOURCES, params)

        team_plan = self.dispatch(self.logistics, protocol.ASSIGN_TEAMS, {"zones": zones, "teams": teams}) if teams else None

        return {
            "zones": zones,
            "triage_notes": triaged["triage_notes"],
            "triage_method": triaged.get("triage_method", "rules"),
            "allocation": allocation,
            "teams": team_plan,
            "explanation": explain_plan(zones, allocation, team_plan, available_volunteers),
        }

    def assign_task(self, zones: list, available_volunteers: int) -> dict:
        """Backward-compatible single step: allocation only."""
        return self.dispatch(self.worker, protocol.ALLOCATE_RESOURCES, {
            "zones": zones,
            "available_volunteers": available_volunteers,
        })

    def health_check(self) -> dict:
        return {"status": "OK", "timestamp": datetime.now(timezone.utc).isoformat()}
