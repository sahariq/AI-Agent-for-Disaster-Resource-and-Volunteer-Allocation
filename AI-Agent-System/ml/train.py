"""
Train and evaluate the needs classifier.

    cd AI-Agent-System
    python -m ml.train            # downloads the data on first run (~3.6 MB)

Data: "Disaster Response Messages" (Figure Eight), via the Hugging Face hub:
https://huggingface.co/datasets/community-datasets/disaster_response_messages
Its licence is listed as "unknown", so the data is downloaded on demand and not
committed to this repository.

Process:
  1. train on the train split
  2. tune one decision threshold per label on the validation split
  3. report precision / recall / F1 on the untouched test split, for the model
     and for a keyword baseline, and save them to ml/artifacts/metrics.json
"""

import json
import time
import urllib.request
from pathlib import Path

import numpy as np

from .needs_model import DEFAULT_MODEL_PATH, LABELS, NeedsClassifier, keyword_baseline, reset_model_cache

BASE_URL = ("https://huggingface.co/api/datasets/community-datasets/"
            "disaster_response_messages/parquet/default/{split}/0.parquet")
DATA_DIR = Path(__file__).resolve().parents[1] / "ml_data"
METRICS_PATH = DEFAULT_MODEL_PATH.parent / "metrics.json"


def download(split: str) -> Path:
    path = DATA_DIR / f"{split}.parquet"
    if not path.exists():
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {split} split...")
        urllib.request.urlretrieve(BASE_URL.format(split=split), path)
    return path


def load_split(split: str):
    import pandas as pd

    df = pd.read_parquet(download(split))
    df = df[df["related"] != 2]                       # 2 = ambiguous annotation; drop
    df = df[df["message"].str.strip().str.len() > 0]
    y = df[LABELS].clip(upper=1).to_numpy(dtype=int)
    return df["message"].tolist(), y


def score(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    from sklearn.metrics import f1_score, precision_recall_fscore_support

    p, r, f, support = precision_recall_fscore_support(y_true, y_pred, zero_division=0)
    return {
        "micro_f1": round(float(f1_score(y_true, y_pred, average="micro", zero_division=0)), 4),
        "macro_f1": round(float(f1_score(y_true, y_pred, average="macro", zero_division=0)), 4),
        "per_label": {
            label: {"precision": round(float(p[j]), 3), "recall": round(float(r[j]), 3),
                    "f1": round(float(f[j]), 3), "support": int(support[j])}
            for j, label in enumerate(LABELS)
        },
    }


def main() -> None:
    x_train, y_train = load_split("train")
    x_val, y_val = load_split("validation")
    x_test, y_test = load_split("test")
    print(f"Messages: train {len(x_train)}, validation {len(x_val)}, test {len(x_test)}")

    t0 = time.time()
    model = NeedsClassifier().fit(x_train, y_train)
    model.tune_thresholds(x_val, y_val)
    print(f"Trained in {time.time() - t0:.1f}s")

    ml = score(y_test, model.predict_matrix(x_test))
    base = score(y_test, keyword_baseline(x_test))

    print(f"\n{'label':24} {'support':>7} {'keywords F1':>12} {'model F1':>9}")
    for label in LABELS:
        m, b = ml["per_label"][label], base["per_label"][label]
        print(f"{label:24} {m['support']:>7} {b['f1']:>12.2f} {m['f1']:>9.2f}")
    print(f"\n{'micro F1':24} {'':>7} {base['micro_f1']:>12.3f} {ml['micro_f1']:>9.3f}")
    print(f"{'macro F1':24} {'':>7} {base['macro_f1']:>12.3f} {ml['macro_f1']:>9.3f}")

    metrics = {
        "dataset": "community-datasets/disaster_response_messages",
        "split_sizes": {"train": len(x_train), "validation": len(x_val), "test": len(x_test)},
        "model": ml,
        "keyword_baseline": base,
        "thresholds": model.thresholds,
    }
    model.save(metadata={"test_micro_f1": ml["micro_f1"], "test_macro_f1": ml["macro_f1"]})
    METRICS_PATH.write_text(json.dumps(metrics, indent=2))
    print(f"\nSaved model to {DEFAULT_MODEL_PATH}\nSaved metrics to {METRICS_PATH}")


def ensure_model() -> bool:
    """
    Make sure a trained model exists, training one if needed (used by the
    dashboard on hosts where the model file is not in git). Returns True if a
    model is available afterwards; never raises, so callers can fall back to
    keyword rules.
    """
    if DEFAULT_MODEL_PATH.exists():
        return True
    try:
        main()
        return True
    except Exception as e:  # no network, out of memory, ...
        print(f"[ml.train] Could not train the needs classifier: {e}")
        return False
    finally:
        reset_model_cache()


if __name__ == "__main__":
    main()
