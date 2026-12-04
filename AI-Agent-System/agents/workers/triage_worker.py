from triage import estimate_required_volunteers, estimate_severity, parse_reports, predict_needs, skill_strength
from .worker_base import AbstractWorkerAgent

_DEFAULT = object()


class TriageWorker(AbstractWorkerAgent):
    """
    Prepares zones for allocation:
      * turns free-text field reports into new zones
      * predicts each zone's needs (medical help, search and rescue, food, ...)
        with the trained classifier in ml/, when available
      * fills in a missing severity or required_volunteers
      * infers which team specialties each zone needs (required_skills) and how
        strongly (skill_strength, 0-1), from the model and keyword rules

    Values already present on a zone are never overwritten. Without a trained
    model (run `python -m ml.train`) it falls back to keyword rules only.
    """

    def __init__(self, agent_id: str, supervisor_id: str, model=_DEFAULT, **kwargs):
        super().__init__(agent_id, supervisor_id, **kwargs)
        if model is _DEFAULT:
            from ml.needs_model import get_default_model
            model = get_default_model()
        self.model = model
        self.method = "ml+rules" if model is not None else "rules"
        self.log(f"Triage method: {self.method}")

    def process_task(self, task_data: dict) -> dict:
        zones = [dict(z) for z in task_data.get("zones", [])]
        reports = task_data.get("field_reports") or ""
        if reports.strip():
            new = parse_reports(reports)
            self.log(f"Parsed {len(new)} field report(s) into zones.")
            zones.extend(new)

        specialties = task_data.get("specialties")
        notes = []
        for z in zones:
            needs = predict_needs(z, self.model) if self.model is not None else None
            if needs is not None:
                z["predicted_needs"] = needs
            filled = []
            if "severity" not in z:
                z["severity"] = estimate_severity(z, needs)
                filled.append(f"severity={z['severity']}")
            if "required_volunteers" not in z:
                z["required_volunteers"] = estimate_required_volunteers(z)
                filled.append(f"required_volunteers={z['required_volunteers']}")
            strength = skill_strength(z, specialties, needs)
            z.setdefault("skill_strength", strength)
            z.setdefault("required_skills", list(strength))
            if filled:
                notes.append({"zone_id": z["id"], "estimated": filled})
        return {"zones": zones, "triage_notes": notes, "triage_method": self.method}
