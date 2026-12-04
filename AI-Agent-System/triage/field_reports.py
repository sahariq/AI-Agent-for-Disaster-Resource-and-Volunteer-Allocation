"""
Turn short free-text field reports into zone dictionaries, using regular expressions.

One report per line (or per non-empty paragraph), for example:

    Bridge collapsed near Sector 4, ~20 injured, gas leak reported
    Riverside: homes submerged, 150 people stranded, need boats
    Sector 9 (40.71, -74.00): minor damage, 5 injured

Recognised pieces:
  * a location: "Name:" prefix, or "near/at/in <Place>"
  * coordinates: "(lat, lon)"
  * a victim count: "<n> injured|people|victims|stranded|trapped|casualties"
    (a leading "~", "about" or "approx" is allowed)
  * hazards: matched from a fixed keyword list
Anything not recognised stays in report_text, which triage also scans.
"""

import re
from typing import Dict, List

HAZARD_KEYWORDS = {
    "gas leak": "Gas leaks",
    "fire": "Fire",
    "flood": "Flooding",
    "submerged": "Flooding",
    "collapse": "Structural collapse",
    "chemical": "Chemical contamination",
    "toxic": "Toxic fumes",
    "power line": "Downed power lines",
    "electrical": "Electrical hazards",
    "landslide": "Landslide",
    "mudslide": "Mudslides",
    "smoke": "Smoke inhalation",
    "debris": "Debris",
}

_COORDS = re.compile(r"\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\)")
_VICTIMS = re.compile(
    r"(?:~|about\s+|approx\.?\s+|around\s+)?(\d+)\s*\+?\s*"
    r"(?:people\s+)?(injured|people|persons|victims|stranded|trapped|casualties|dead|missing|wounded)",
    re.I,
)
_PREFIX = re.compile(r"^\s*([A-Z][\w .'-]{1,40}?)\s*(?:\([^)]*\))?\s*:\s*")
_NEAR = re.compile(r"\b(?:near|at|in)\s+((?:[A-Z][\w'-]*)(?:\s+(?:[A-Z][\w'-]*|\d+))*)")


def parse_report(text: str, zone_id: str) -> Dict:
    text = text.strip()
    zone: Dict = {"id": zone_id, "report_text": text, "source": "field_report"}

    m = _PREFIX.match(text)
    if m:
        zone["name"] = re.sub(r"^(?:near|at|in)\s+", "", m.group(1).strip(), flags=re.I)
    else:
        m = _NEAR.search(text)
        zone["name"] = m.group(1).strip() if m else f"Reported area {zone_id}"

    m = _COORDS.search(text)
    if m:
        zone["latitude"], zone["longitude"] = float(m.group(1)), float(m.group(2))

    counts = [int(n) for n, _ in _VICTIMS.findall(text)]
    zone["estimated_victims"] = sum(counts)

    lower = text.lower()
    hazards: List[str] = []
    for key, label in HAZARD_KEYWORDS.items():
        if key in lower and label not in hazards:
            hazards.append(label)
    zone["hazards"] = hazards
    zone.setdefault("resources_needed", [])
    return zone


def parse_reports(text: str, id_prefix: str = "R") -> List[Dict]:
    """Parse several reports (one per line) into zones with ids R1, R2, ..."""
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return [parse_report(line, f"{id_prefix}{i}") for i, line in enumerate(lines, start=1)]
