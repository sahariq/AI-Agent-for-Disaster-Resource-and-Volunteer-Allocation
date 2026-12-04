import json
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from communication.models import Message
from communication import protocol
from memory.ltm_store import LTMStore

# Default location for agent memory: AI-Agent-System/LTM/<agent_id>/ltm.sqlite3
DEFAULT_LTM_ROOT = Path(__file__).resolve().parents[2] / "LTM"


class AbstractWorkerAgent(ABC):
    """
    Base class for worker agents: message handling, completion reports and
    Long-Term Memory (LTM).

    Reports are delivered through `outbox` (a callable taking the report dict).
    The supervisor wires this to its own `receive_report`; without one, reports
    are printed.
    """

    def __init__(
        self,
        agent_id: str,
        supervisor_id: str,
        ltm_root: Optional[Path] = None,
        outbox: Optional[Callable[[dict], None]] = None,
        verbose: bool = True,
    ):
        self._id = agent_id
        self._supervisor_id = supervisor_id
        self._current_task_id = None
        self.outbox = outbox
        self.verbose = verbose
        self.ltm = LTMStore(Path(ltm_root or DEFAULT_LTM_ROOT) / agent_id / "ltm.sqlite3")

    @property
    def id(self) -> str:
        return self._id

    def log(self, text: str) -> None:
        if self.verbose:
            print(f"[{self._id}] {text}")

    # --- Subclass hook --------------------------------------------------
    @abstractmethod
    def process_task(self, task_data: dict) -> dict:
        """The worker's business logic. Must return a dict of results."""

    # --- Long-Term Memory -------------------------------------------------
    def write_to_ltm(self, key: str, value: Any) -> bool:
        try:
            self.ltm.put(key, value)
            return True
        except Exception as e:  # memory is an optimisation; never fail the task over it
            self.log(f"ERROR writing to LTM: {e}")
            return False

    def read_from_ltm(self, key: str) -> Optional[Any]:
        try:
            return self.ltm.get(key)
        except Exception as e:
            self.log(f"ERROR reading from LTM: {e}")
            return None

    # --- Messaging --------------------------------------------------------
    def send_message(self, recipient: str, message_obj: dict) -> None:
        if self.outbox is not None:
            self.outbox(message_obj)
        else:
            print(f"[{self._id}] Sending message to {recipient}:")
            print(json.dumps(message_obj, indent=2))

    def handle_incoming_message(self, json_message: str) -> None:
        """Receive a task_assignment message from the supervisor and run it."""
        try:
            message = json.loads(json_message)
        except json.JSONDecodeError as e:
            self.log(f"ERROR decoding message: {e}")
            return
        if message.get("type") == protocol.TASK_ASSIGNMENT:
            task = message.get("task", {})
            self._current_task_id = message.get("message_id")
            self.log(f"received task: {task.get('name')}")
            self._execute_task(task.get("parameters", {}), self._current_task_id)

    def _execute_task(self, task_data: dict, related_msg_id: str) -> None:
        try:
            results = self.process_task(task_data)
            status = "SUCCESS"
        except Exception as e:
            results = {"error": str(e), "error_type": type(e).__name__, "details": "Task processing failed."}
            status = "FAILURE"
            self.log(f"Task FAILED: {e}")
        self._report_completion(related_msg_id, status, results)

    def _report_completion(self, related_msg_id: str, status: str, results: dict) -> None:
        report = Message.new(
            sender=self._id,
            recipient=self._supervisor_id,
            msg_type=protocol.COMPLETION_REPORT,
            related_message_id=related_msg_id,
            status=status,
            results=results,
        )
        self.send_message(self._supervisor_id, report.model_dump())
        self._current_task_id = None


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
