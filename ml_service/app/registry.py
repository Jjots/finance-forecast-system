import os
import uuid
from pathlib import Path

import joblib

ROOT = Path(os.getenv("MODEL_DIR", "/tmp/ffs-models"))


def _path(ref: str) -> Path:
    return ROOT / f"{uuid.UUID(ref)}.joblib"  # UUID check blocks path traversal


def save(ref: str, artifact: dict) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = _path(ref).with_suffix(".tmp")
    joblib.dump(artifact, tmp)
    tmp.replace(_path(ref))  # atomic publish


def load(ref: str) -> dict:
    return joblib.load(_path(ref))
