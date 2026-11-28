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

    def infer(self, turns: list[tuple[str, str]], *,
              dominant_pair: frozenset[str] = frozenset()) -> dict[str, str]:
        known = [(speaker, text) for speaker, text in turns if speaker != "unknown" and text.strip()]
        if len({speaker for speaker, _ in known}) < 2:
            return {}
        scores = self.features.transform([text for _, text in known]) @ self.weights + self.intercept
        evidence = Counter()
        for (speaker, _), score in zip(known, scores):
            evidence[speaker] += score
        roles = {speaker: ("customer" if score > 0 else "agent")
                 for speaker, score in evidence.items() if abs(score) >= 1.0}
        if set(roles.values()) == {"customer", "agent"}:
            return roles
        # A short extra cluster can leave a clear two-party call without any roles.
        # Require opposite signs and at least one strong score on the dominant pair.
        if len(dominant_pair) == 2 and dominant_pair <= evidence.keys():
            low, high = sorted(dominant_pair, key=evidence.__getitem__)
            if evidence[low] <= -0.5 and evidence[high] >= 0.5 and (
                evidence[low] <= -1.0 or evidence[high] >= 1.0
            ):
                return {low: "agent", high: "customer"}
        return {}
