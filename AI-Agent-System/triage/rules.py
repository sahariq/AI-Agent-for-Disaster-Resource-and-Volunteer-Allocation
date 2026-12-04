"""
Triage: estimate severity and infer which specialist skills a zone needs.

Two signals are combined:
  * keyword rules (always available)
  * the trained needs classifier in ml/ (used when a `needs` dict from
    `predict_needs` is passed in)
Everything runs locally; no external services are called.
"""

import math
from typing import Dict, List, Optional

# Specialty -> words that signal a zone needs it (matched case-insensitively
# against hazards, resources_needed, infrastructure_damage and report text).
SKILL_KEYWORDS: Dict[str, List[str]] = {
    "Search and Rescue": ["collapse", "trapped", "rubble", "search dog", "structural", "heavy machinery", "missing"],
    "Medical Response": ["medical", "injur", "first aid", "casualt", "wounded", "victim"],
    "Medical Support": ["medical", "injur", "disease", "first aid", "sanitiz", "hypothermia"],
    "Medical Emergency": ["medical", "injur", "burn", "smoke inhalation", "respiratory"],
    "Hazmat": ["chemical", "toxic", "hazmat", "spill", "gas leak", "contaminat", "respirator"],
    "Water Rescue": ["flood", "water", "boat", "raft", "life jacket", "submerged", "amphibious"],
    "Logistics": ["supplies", "water", "blanket", "sandbag", "pump", "transport", "clothing"],
    "Firefighting": ["fire", "ember", "flame", "water tanker", "suppression"],
    "Evacuation Coordination": ["evacuat", "route", "transport", "communication", "visibility"],
}

DAMAGE_LEVELS = {"critical": 5, "severe": 4.5, "high": 4, "moderate": 3, "minor": 2, "low": 1}


def _text_of(zone: Dict) -> str:
    parts = [
        zone.get("infrastructure_damage", ""),
        zone.get("report_text", ""),
        " ".join(zone.get("hazards", [])),
        " ".join(zone.get("resources_needed", [])),
    ]
    return " ".join(parts).lower()


def zone_text(zone: Dict) -> str:
    """The text the needs classifier reads for a zone."""
    return _text_of(zone)


def predict_needs(zone: Dict, model) -> Dict[str, float]:
    """Needs the classifier detects in the zone's text, as {label: probability}."""
    return model.needs(zone_text(zone)) if model is not None else {}


def skill_strength(zone: Dict, specialties: List[str] = None, needs: Optional[Dict[str, float]] = None) -> Dict[str, float]:
    """
    How strongly the zone calls for each specialty, in (0, 1). Only matched specialties appear.

    Keyword part: hits/(hits+1), so one keyword -> 0.5, three -> 0.75.
    Model part (if `needs` given): highest probability among the needs that map to
    the specialty. The stronger of the two signals wins, so the model can add
    skills the keywords miss while keywords still cover specialties the dataset
    has no label for (e.g. Hazmat) and rare labels where the model is weak.
    """
    from ml.needs_model import NEED_TO_SPECIALTY

    text = _text_of(zone)
    candidates = specialties if specialties is not None else list(SKILL_KEYWORDS)
    out = {}
    for s in candidates:
        hits = sum(1 for k in SKILL_KEYWORDS.get(s, []) if k in text)
        kw = hits / (hits + 1) if hits else 0.0
        ml = max((p for need, p in (needs or {}).items() if s in NEED_TO_SPECIALTY.get(need, [])), default=0.0)
        best = max(kw, ml)
        if best > 0:
            out[s] = round(best, 3)
    return out


def infer_required_skills(zone: Dict, specialties: List[str] = None) -> List[str]:
    """Specialties whose keywords appear in the zone's description."""
    return list(skill_strength(zone, specialties))


def urgency(needs: Dict[str, float]) -> float:
    """0-1 urgency from predicted needs: the most urgent need, weighted by its probability."""
    from ml.needs_model import URGENCY_WEIGHTS

    return max((URGENCY_WEIGHTS.get(n, 0.2) * p for n, p in needs.items()), default=0.0)


def estimate_severity(zone: Dict, needs: Optional[Dict[str, float]] = None) -> int:
    """
    Severity 1-5 from damage wording, victim count, number of hazards and, when
    the classifier ran, how urgent the predicted needs are.
    Used only when a zone arrives without a severity (e.g. from a field report).
    """
    text = zone.get("infrastructure_damage", "").lower() + " " + zone.get("report_text", "").lower()
    damage = max((v for k, v in DAMAGE_LEVELS.items() if k in text), default=2.5)
    victims = zone.get("estimated_victims", 0) or 0
    victim_score = min(5.0, 1 + math.log10(1 + victims) * 1.6)  # ~1 at 0, ~4.2 at 100, 5 at ~300+
    hazard_score = min(5.0, 1 + len(zone.get("hazards", [])))
    score = 0.45 * damage + 0.4 * victim_score + 0.15 * hazard_score
    if needs is not None:
        need_score = 1 + 4 * urgency(needs)
        score = 0.5 * score + 0.5 * need_score
    return max(1, min(5, round(score)))


def estimate_required_volunteers(zone: Dict) -> int:
    """Rough staffing need: one volunteer per ~20 victims, at least 2."""
    victims = zone.get("estimated_victims", 0) or 0
    return max(2, math.ceil(victims / 20))
