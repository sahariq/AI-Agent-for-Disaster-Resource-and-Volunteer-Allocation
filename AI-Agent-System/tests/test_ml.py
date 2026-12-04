"""
Tests for the needs classifier and how triage uses it.

The first group trains a tiny model on synthetic text, so it runs without the
downloaded dataset. The last test checks the real trained model and is skipped
if `python -m ml.train` has not been run.
"""

import numpy as np
import pytest

pytest.importorskip("sklearn")

from agents.workers.triage_worker import TriageWorker
from ml.needs_model import DEFAULT_MODEL_PATH, LABELS, NeedsClassifier, keyword_baseline
from triage import estimate_severity, skill_strength, urgency

TEMPLATES = {
    "medical_help": ["my brother is badly injured and needs a doctor", "we need medical help for the wounded"],
    "food": ["we have no food and the children are hungry", "please send rice and food to our camp"],
    "search_and_rescue": ["people are trapped under the rubble", "rescue team needed, family buried in house"],
}


def tiny_dataset(repeat=15):
    texts, rows = [], []
    for label, examples in TEMPLATES.items():
        for ex in examples:
            for i in range(repeat):
                texts.append(f"{ex} {i}")
                rows.append([int(lbl == label) for lbl in LABELS])
    # Plus unrelated chatter so every label has negatives.
    for i in range(repeat * 2):
        texts.append(f"weather update for the region number {i}")
        rows.append([0] * len(LABELS))
    y = np.array(rows)
    # Every label needs at least one positive for one-vs-rest; give unused ones a dummy example.
    for j, label in enumerate(LABELS):
        if y[:, j].sum() == 0:
            texts.append(f"dummy example for {label}")
            extra = np.zeros(len(LABELS), dtype=int)
            extra[j] = 1
            y = np.vstack([y, extra])
    return texts, y


@pytest.fixture(scope="module")
def tiny_model():
    texts, y = tiny_dataset()
    return NeedsClassifier().fit(texts, y)


class FakeModel:
    """Stands in for a classifier: returns fixed needs."""

    def __init__(self, needs):
        self._needs = needs

    def needs(self, text):
        return dict(self._needs)


def test_tiny_model_learns_labels(tiny_model):
    needs = tiny_model.needs("there are people trapped under rubble, send a rescue team")
    assert "search_and_rescue" in needs
    assert "food" not in needs


def test_save_and_load_roundtrip(tiny_model, tmp_path):
    path = tmp_path / "m.joblib"
    tiny_model.thresholds["food"] = 0.3
    tiny_model.save(path)
    loaded = NeedsClassifier.load(path)
    assert loaded.thresholds["food"] == 0.3
    text = "we have no food"
    assert loaded.predict_proba([text]) == tiny_model.predict_proba([text])


def test_keyword_baseline_shape():
    preds = keyword_baseline(["people trapped in rubble", "nothing here"])
    assert preds.shape == (2, len(LABELS))
    assert preds[0, LABELS.index("search_and_rescue")] == 1
    assert preds[1].sum() == 0


def test_model_adds_skills_keywords_miss():
    zone = {"report_text": "my uncle is stuck and cannot get out"}  # no rescue keyword
    assert "Search and Rescue" not in skill_strength(zone, ["Search and Rescue"])
    with_model = skill_strength(zone, ["Search and Rescue"], {"search_and_rescue": 0.8})
    assert with_model["Search and Rescue"] == 0.8


def test_keywords_still_cover_specialties_without_a_label():
    zone = {"hazards": ["Chemical contamination", "Toxic fumes"]}
    assert "Hazmat" in skill_strength(zone, ["Hazmat"], {"food": 0.9})


def test_urgent_needs_raise_severity():
    zone = {"report_text": "reports from the area", "estimated_victims": 10}
    calm = estimate_severity(zone, {"clothing": 0.6})
    urgent = estimate_severity(zone, {"death": 0.95, "search_and_rescue": 0.9})
    assert urgent > calm
    assert urgency({}) == 0.0


def test_triage_worker_uses_model(tmp_path):
    w = TriageWorker("T", "S", model=FakeModel({"medical_help": 0.9}), ltm_root=tmp_path, verbose=False)
    out = w.process_task({
        "zones": [{"id": "Z", "report_text": "help"}],
        "specialties": ["Medical Response", "Firefighting"],
    })
    z = out["zones"][0]
    assert out["triage_method"] == "ml+rules"
    assert z["predicted_needs"] == {"medical_help": 0.9}
    assert z["required_skills"] == ["Medical Response"]


def test_triage_worker_falls_back_to_rules(tmp_path):
    w = TriageWorker("T", "S", model=None, ltm_root=tmp_path, verbose=False)
    out = w.process_task({"zones": [{"id": "Z", "hazards": ["Active fire"]}], "specialties": ["Firefighting"]})
    assert out["triage_method"] == "rules"
    assert "predicted_needs" not in out["zones"][0]
    assert out["zones"][0]["required_skills"] == ["Firefighting"]


@pytest.mark.skipif(not DEFAULT_MODEL_PATH.exists(), reason="run `python -m ml.train` first")
def test_trained_model_on_realistic_reports():
    model = NeedsClassifier.load()
    assert "search_and_rescue" in model.needs("Several families trapped under collapsed houses, please send rescue")
    assert "food" in model.needs("We have not eaten in three days, we need food and water")
    assert "medical_help" in model.needs("Many injured people here and no doctor, we need medical help")


def test_ensure_model_falls_back_when_training_fails(tmp_path, monkeypatch):
    import ml.train as train

    monkeypatch.setattr(train, "DEFAULT_MODEL_PATH", tmp_path / "missing.joblib")

    def boom():
        raise OSError("no network")

    monkeypatch.setattr(train, "main", boom)
    assert train.ensure_model() is False
