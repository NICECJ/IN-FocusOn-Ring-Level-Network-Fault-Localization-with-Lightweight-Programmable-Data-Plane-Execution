from __future__ import annotations

from typing import Iterable, List, Sequence

from .graph import Graph, Link, canonical_link
from .themis import PassivePrediction, topology_features


class XGBoostFailureLocator:
    """Optional Themis passive locator using xgboost when installed."""

    def __init__(self) -> None:
        try:
            import xgboost as xgb  # type: ignore
        except ImportError as exc:
            raise RuntimeError("Install xgboost to use XGBoostFailureLocator.") from exc
        self._xgb = xgb
        self._model = None
        self._labels: List[Link] = []

    def fit(self, graph: Graph, monitors: Sequence[str], failures: Iterable[Link] | None = None) -> None:
        self._labels = [canonical_link(*link) for link in (tuple(failures) if failures else graph.links)]
        x_train = [topology_features(graph, monitors, failed_link=link) for link in self._labels]
        y_train = list(range(len(self._labels)))
        self._model = self._xgb.XGBClassifier(
            objective="multi:softprob",
            eval_metric="mlogloss",
            n_estimators=50,
            max_depth=3,
            learning_rate=0.2,
        )
        self._model.fit(x_train, y_train)

    def predict(self, features: Sequence[float], top_k: int = 3) -> List[PassivePrediction]:
        if self._model is None:
            raise RuntimeError("XGBoostFailureLocator.fit must be called before predict.")
        probabilities = self._model.predict_proba([tuple(features)])[0]
        order = sorted(range(len(probabilities)), key=lambda idx: probabilities[idx], reverse=True)
        return [
            PassivePrediction(self._labels[idx], 1.0 - float(probabilities[idx]), float(probabilities[idx]))
            for idx in order[:top_k]
        ]


class PretrainedXGBoostFailureLocator:
    """Themis PFLS locator backed by a model trained from real trial rows."""

    def __init__(self, model_path: str, labels_path: str) -> None:
        try:
            import xgboost as xgb  # type: ignore
        except ImportError as exc:
            raise RuntimeError("Install xgboost to use PretrainedXGBoostFailureLocator.") from exc
        import json

        self._model = xgb.XGBClassifier()
        self._model.load_model(model_path)
        labels = json.loads(open(labels_path).read())
        self._labels: List[Link] = [tuple(label.split("-", 1)) for label in labels]  # type: ignore[list-item]

    def fit(self, graph: Graph, monitors: Sequence[str], failures: Iterable[Link] | None = None) -> None:
        return None

    def predict(self, features: Sequence[float], top_k: int = 3) -> List[PassivePrediction]:
        expected = getattr(self._model, "n_features_in_", None)
        if expected is not None and int(expected) != len(features):
            raise RuntimeError(
                "Pretrained XGBoost expects %d features, got %d. Rebuild the dataset with the same hosts, active pairs, monitors and window settings used for the real run."
                % (int(expected), len(features))
            )
        probabilities = self._model.predict_proba([tuple(features)])[0]
        order = sorted(range(len(probabilities)), key=lambda idx: probabilities[idx], reverse=True)
        return [
            PassivePrediction(self._labels[idx], 1.0 - float(probabilities[idx]), float(probabilities[idx]))
            for idx in order[:top_k]
        ]
