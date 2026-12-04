"""
Needs classifier: predicts what a disaster message is asking for
(medical help, search and rescue, food, shelter, ...).

Model: TF-IDF word 1-2-grams + character 3-5-grams, then one logistic
regression per label (one-vs-rest). Each label gets its own decision threshold,
tuned on the validation split to maximise F1.

Trained on the "Disaster Response Messages" dataset (Figure Eight): ~26k real
messages from the 2010 Haiti and Chile earthquakes, the 2010 Pakistan floods,
Hurricane Sandy and news reports. See ml/train.py.
"""

from pathlib import Path
from typing import Dict, Iterable, List, Optional

import numpy as np

# Labels we train on (the dataset has 36; these are the ones that matter for
# triage and have enough positive examples).
LABELS: List[str] = [
    "request", "medical_help", "medical_products", "search_and_rescue", "death",
    "missing_people", "security", "water", "food", "shelter", "clothing", "refugees",
    "buildings", "electricity", "transport", "hospitals", "infrastructure_related",
    "floods", "storm", "fire", "earthquake", "cold",
]

# Which response-team specialty each need calls for.
NEED_TO_SPECIALTY: Dict[str, List[str]] = {
    "search_and_rescue": ["Search and Rescue"],
    "missing_people": ["Search and Rescue"],
    "buildings": ["Search and Rescue"],
    "death": ["Search and Rescue", "Medical Response", "Medical Emergency"],
    "medical_help": ["Medical Response", "Medical Support", "Medical Emergency"],
    "medical_products": ["Medical Response", "Medical Support"],
    "hospitals": ["Medical Response", "Medical Support"],
    "floods": ["Water Rescue"],
    "fire": ["Firefighting"],
    "water": ["Logistics"],
    "food": ["Logistics"],
    "shelter": ["Logistics"],
    "clothing": ["Logistics"],
    "transport": ["Logistics", "Evacuation Coordination"],
    "refugees": ["Evacuation Coordination"],
}

# How urgent each need is when computing severity (hand-set: the dataset has
# no severity labels, so the model predicts needs and these weights turn needs
# into urgency).
URGENCY_WEIGHTS: Dict[str, float] = {
    "death": 1.0, "search_and_rescue": 1.0, "missing_people": 0.9, "medical_help": 0.9,
    "fire": 0.8, "floods": 0.7, "hospitals": 0.7, "medical_products": 0.6, "security": 0.6,
    "buildings": 0.6, "water": 0.6, "food": 0.5, "shelter": 0.5, "cold": 0.4,
    "refugees": 0.4, "electricity": 0.3, "transport": 0.3, "clothing": 0.3,
}

# Keyword baseline, used only to compare against the model in ml/train.py.
BASELINE_KEYWORDS: Dict[str, List[str]] = {
    "request": ["need", "please", "help", "send", "asking", "request"],
    "medical_help": ["medical", "doctor", "injur", "hurt", "sick", "wounded", "nurse"],
    "medical_products": ["medicine", "medication", "drug", "first aid", "supplies"],
    "search_and_rescue": ["trapped", "rubble", "rescue", "under the", "buried"],
    "death": ["dead", "died", "death", "killed", "bodies", "corpse"],
    "missing_people": ["missing", "lost", "looking for", "can't find"],
    "security": ["loot", "violence", "gang", "robbery", "security", "attack"],
    "water": ["water", "drink", "thirst"],
    "food": ["food", "hungry", "eat", "rice", "starv"],
    "shelter": ["shelter", "tent", "homeless", "sleep outside", "roof"],
    "clothing": ["cloth", "blanket", "shoes"],
    "refugees": ["refugee", "displaced", "camp", "evacuee"],
    "buildings": ["house", "building", "collapse", "destroyed", "home"],
    "electricity": ["electric", "power", "blackout"],
    "transport": ["road", "transport", "bridge", "truck", "car"],
    "hospitals": ["hospital", "clinic"],
    "infrastructure_related": ["road", "bridge", "power", "electric", "infrastructure"],
    "floods": ["flood", "water level", "submerged", "inundat"],
    "storm": ["storm", "hurricane", "wind", "cyclone", "typhoon"],
    "fire": ["fire", "burn", "flame", "smoke"],
    "earthquake": ["earthquake", "quake", "tremor", "aftershock"],
    "cold": ["cold", "freez", "snow", "winter"],
}

DEFAULT_MODEL_PATH = Path(__file__).resolve().parent / "artifacts" / "needs_classifier.joblib"


def keyword_baseline(texts: Iterable[str]) -> np.ndarray:
    """0/1 predictions from the keyword lists above (rows = texts, cols = LABELS)."""
    texts = [t.lower() for t in texts]
    return np.array([
        [int(any(k in t for k in BASELINE_KEYWORDS[label])) for label in LABELS]
        for t in texts
    ])


class NeedsClassifier:
    def __init__(self, pipeline=None, thresholds: Optional[Dict[str, float]] = None):
        self.pipeline = pipeline
        self.thresholds = thresholds or {label: 0.5 for label in LABELS}

    # -- training ---------------------------------------------------------------
    @staticmethod
    def build_pipeline():
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.multiclass import OneVsRestClassifier
        from sklearn.pipeline import FeatureUnion, Pipeline

        features = FeatureUnion([
            ("words", TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=60000,
                                      sublinear_tf=True, strip_accents="unicode")),
            ("chars", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3,
                                      max_features=80000, sublinear_tf=True)),
        ])
        clf = OneVsRestClassifier(
            LogisticRegression(C=4.0, class_weight="balanced", max_iter=2000, solver="liblinear"),
        )  # single process: joblib's shared memory breaks liblinear ("WRITEBACKIFCOPY base is read-only")
        return Pipeline([("features", features), ("clf", clf)])

    def fit(self, texts: List[str], y: np.ndarray) -> "NeedsClassifier":
        self.pipeline = self.build_pipeline().fit(texts, y)
        return self

    def tune_thresholds(self, texts: List[str], y: np.ndarray) -> Dict[str, float]:
        """Pick, per label, the threshold that maximises F1 on held-out data."""
        from sklearn.metrics import f1_score

        proba = self.pipeline.predict_proba(texts)
        grid = np.round(np.arange(0.1, 0.91, 0.025), 3)
        for j, label in enumerate(LABELS):
            scores = [f1_score(y[:, j], proba[:, j] >= t, zero_division=0) for t in grid]
            self.thresholds[label] = float(grid[int(np.argmax(scores))])
        return self.thresholds

    # -- inference --------------------------------------------------------------
    def predict_proba(self, texts: List[str]) -> List[Dict[str, float]]:
        proba = self.pipeline.predict_proba(list(texts))
        return [{label: float(p[j]) for j, label in enumerate(LABELS)} for p in proba]

    def predict_matrix(self, texts: List[str]) -> np.ndarray:
        proba = self.pipeline.predict_proba(list(texts))
        thr = np.array([self.thresholds[label] for label in LABELS])
        return (proba >= thr).astype(int)

    def needs(self, text: str) -> Dict[str, float]:
        """Needs predicted for one text, as {label: probability}, above threshold only."""
        p = self.predict_proba([text])[0]
        return {label: round(v, 3) for label, v in p.items() if v >= self.thresholds[label]}

    # -- persistence ----------------------------------------------------------
    def save(self, path: Path = DEFAULT_MODEL_PATH, metadata: Optional[dict] = None) -> None:
        import joblib

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump({"pipeline": self.pipeline, "thresholds": self.thresholds,
                     "labels": LABELS, "metadata": metadata or {}}, path)

    @classmethod
    def load(cls, path: Path = DEFAULT_MODEL_PATH) -> "NeedsClassifier":
        """Load a model trained by ml/train.py. joblib uses pickle: only load files you created."""
        import joblib

        blob = joblib.load(path)
        if blob.get("labels") != LABELS:
            raise ValueError("Model was trained with a different label set; retrain with ml/train.py")
        return cls(blob["pipeline"], blob["thresholds"])


_cached: Dict[str, Optional[NeedsClassifier]] = {}


def get_default_model(path: Path = DEFAULT_MODEL_PATH) -> Optional[NeedsClassifier]:
    """The trained model if it exists and scikit-learn is installed, else None (cached)."""
    key = str(path)
    if key not in _cached:
        try:
            _cached[key] = NeedsClassifier.load(path) if Path(path).exists() else None
        except Exception as e:  # missing sklearn, incompatible file, ...
            print(f"[needs_model] Could not load {path}: {e}. Falling back to keyword rules.")
            _cached[key] = None
    return _cached[key]


def reset_model_cache() -> None:
    """Forget cached load results, e.g. after training a new model file."""
    _cached.clear()
