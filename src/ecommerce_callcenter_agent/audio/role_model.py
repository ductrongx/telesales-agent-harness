"""Local role classifier for calls where transcript rules assigned no roles."""
from collections import Counter
import json
import math
from pathlib import Path


def role_features():
    from sklearn.feature_extraction.text import HashingVectorizer

    return HashingVectorizer(analyzer="char", ngram_range=(2, 5), n_features=16384)


class LocalRoleModel:
    def __init__(self, path: Path):
        import numpy as np

        data = json.loads(path.read_bytes())
        self.features = role_features()
        self.weights = np.asarray(data["weights"], dtype=float)
        self.intercept = float(data["intercept"])
        if (data["version"] != 1 or self.weights.shape != (self.features.n_features,)
                or not np.isfinite(self.weights).all() or not math.isfinite(self.intercept)):
            raise ValueError("Invalid local role model")

    def infer(self, turns: list[tuple[str, str]]) -> dict[str, str]:
        known = [(speaker, text) for speaker, text in turns if speaker != "unknown" and text.strip()]
        if len({speaker for speaker, _ in known}) < 2:
            return {}
        scores = self.features.transform([text for _, text in known]) @ self.weights + self.intercept
        evidence = Counter()
        for (speaker, _), score in zip(known, scores):
            evidence[speaker] += score
        roles = {speaker: ("customer" if score > 0 else "agent")
                 for speaker, score in evidence.items() if abs(score) >= 1.0}
        return roles if set(roles.values()) == {"customer", "agent"} else {}
