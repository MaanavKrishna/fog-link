"""Evaluator for the exported fog probability model (data/out/fog_model.json). Standard library only.

The model file holds one scorer per visibility threshold (550 m, 200 m). A scorer is a gradient-boosted tree
ensemble ("gbt") or a logistic regression ("lr"), followed by an isotonic calibration map. This module only reads
and evaluates what the file says, in the same arithmetic order as the data pipeline's reference implementation
(data/build/fog_model_reference.py), so the data pipeline's test vectors reproduce to the last decimals.

Scorer shapes:

    {"kind": "gbt", "baseline": -1.2,
     "trees": [[{"leaf": false, "feature": 0, "threshold": 1.5, "left": 1, "right": 2, "missingLeft": true},
                {"leaf": true, "value": 0.2}, {"leaf": true, "value": -0.1}], ...],
     "calibration": {"x": [...], "y": [...]}}
        go left when value <= threshold; a missing value goes left when missingLeft;
        probability before calibration = sigmoid(baseline + sum of leaf values)

    {"kind": "lr", "medians": [...], "missingIndicatorColumns": [3, 7], "intercept": -2.0,
     "coef": [...], "mean": [...], "scale": [...], "calibration": {...}}
        missing values take the median, one 0/1 column per listed feature says it was missing, then
        sigmoid(intercept + sum(coef * (x - mean) / scale))

    calibration: linear between the points, flat outside them.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any


class ModelFormatError(ValueError):
    """The model file does not have a shape this evaluator can read. The model is then not used at all."""


Features = Sequence[float | None]  # None or NaN means missing


def _missing(v: float | None) -> bool:
    return v is None or v != v


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ModelFormatError(f"{what} must be a finite number")
    return float(value)


def _threshold(value: Any, what: str) -> float:
    """A split threshold may be +/-infinity (every present value goes one way), never NaN."""
    if isinstance(value, bool) or not isinstance(value, int | float) or math.isnan(value):
        raise ModelFormatError(f"{what} must be a number")
    return float(value)


def _index(value: Any, size: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < size:
        raise ModelFormatError(f"{what} must be an index below {size}")
    return value


def _numbers(values: Any, size: int, what: str) -> tuple[float, ...]:
    if not isinstance(values, list) or len(values) != size:
        raise ModelFormatError(f"{what} must be a list of {size} numbers")
    return tuple(_number(v, f"{what}[{i}]") for i, v in enumerate(values))


# ---------- trees ----------


@dataclass(frozen=True)
class _Node:
    leaf: bool
    value: float = 0.0
    feature: int = -1
    threshold: float = 0.0
    left: int = -1
    right: int = -1
    missing_left: bool = True


def _read_tree(nodes: Any, n_features: int, where: str) -> tuple[_Node, ...]:
    if not isinstance(nodes, list) or not nodes:
        raise ModelFormatError(f"{where} must be a non-empty list of nodes")
    out: list[_Node] = []
    for k, n in enumerate(nodes):
        at = f"{where}[{k}]"
        if not isinstance(n, Mapping) or not isinstance(n.get("leaf"), bool):
            raise ModelFormatError(f"{at} must be an object with a true or false leaf")
        if n["leaf"]:
            out.append(_Node(True, value=_number(n.get("value"), f"{at}.value")))
            continue
        if not isinstance(n.get("missingLeft"), bool):
            raise ModelFormatError(f"{at}.missingLeft must be true or false")
        out.append(
            _Node(
                False,
                feature=_index(n.get("feature"), n_features, f"{at}.feature"),
                threshold=_threshold(n.get("threshold"), f"{at}.threshold"),
                left=_index(n.get("left"), len(nodes), f"{at}.left"),
                right=_index(n.get("right"), len(nodes), f"{at}.right"),
                missing_left=n["missingLeft"],
            )
        )
    return tuple(out)


@dataclass(frozen=True)
class Trees:
    baseline: float
    trees: tuple[tuple[_Node, ...], ...]

    @staticmethod
    def _value(nodes: tuple[_Node, ...], x: Features) -> float:
        n = nodes[0]
        for _ in range(len(nodes)):
            if n.leaf:
                return n.value
            v = x[n.feature]
            if v is None or v != v:
                n = nodes[n.left if n.missing_left else n.right]
            else:
                n = nodes[n.left if v <= n.threshold else n.right]
        if n.leaf:
            return n.value
        raise ModelFormatError("a tree walk did not reach a leaf")

    def raw(self, x: Features) -> float:
        return _sigmoid(self.baseline + sum(self._value(t, x) for t in self.trees))


def _read_trees(spec: Mapping[str, Any], n_features: int) -> Trees:
    trees = spec.get("trees")
    if not isinstance(trees, list) or not trees:
        raise ModelFormatError("trees must be a non-empty list")
    return Trees(
        _number(spec.get("baseline"), "baseline"),
        tuple(_read_tree(t, n_features, f"trees[{i}]") for i, t in enumerate(trees)),
    )


# ---------- logistic regression ----------


@dataclass(frozen=True)
class Logistic:
    medians: tuple[float, ...]
    indicators: tuple[int, ...]
    intercept: float
    coef: tuple[float, ...]
    mean: tuple[float, ...]
    scale: tuple[float, ...]

    def raw(self, x: Features) -> float:
        xi = [self.medians[i] if v is None or v != v else float(v) for i, v in enumerate(x)]
        xi += [1.0 if _missing(x[i]) else 0.0 for i in self.indicators]
        z = self.intercept + sum(
            c * (v - mu) / sd for c, v, mu, sd in zip(self.coef, xi, self.mean, self.scale, strict=True)
        )
        return _sigmoid(z)


def _read_logistic(spec: Mapping[str, Any], n_features: int) -> Logistic:
    medians = _numbers(spec.get("medians"), n_features, "medians")
    cols = spec.get("missingIndicatorColumns")
    if not isinstance(cols, list):
        raise ModelFormatError("missingIndicatorColumns must be a list")
    indicators = tuple(_index(c, n_features, "missingIndicatorColumns") for c in cols)
    width = n_features + len(indicators)
    scale = _numbers(spec.get("scale"), width, "scale")
    if any(s == 0 for s in scale):
        raise ModelFormatError("scale must not be zero")
    return Logistic(
        medians,
        indicators,
        _number(spec.get("intercept"), "intercept"),
        _numbers(spec.get("coef"), width, "coef"),
        _numbers(spec.get("mean"), width, "mean"),
        scale,
    )


# ---------- calibration ----------


@dataclass(frozen=True)
class Isotonic:
    x: tuple[float, ...]
    y: tuple[float, ...]

    def apply(self, p: float) -> float:
        xs, ys = self.x, self.y
        if p <= xs[0]:
            return ys[0]
        if p >= xs[-1]:
            return ys[-1]
        lo, hi = 0, len(xs) - 1  # same search as the reference implementation
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if xs[mid] <= p:
                lo = mid
            else:
                hi = mid
        if xs[hi] == xs[lo]:
            return ys[hi]
        return ys[lo] + (ys[hi] - ys[lo]) * (p - xs[lo]) / (xs[hi] - xs[lo])


def read_calibration(spec: Any) -> Isotonic:
    if not isinstance(spec, Mapping):
        raise ModelFormatError("calibration must be an object with x and y")
    xs, ys = spec.get("x"), spec.get("y")
    if not isinstance(xs, list) or not isinstance(ys, list) or len(xs) != len(ys) or len(xs) < 2:
        raise ModelFormatError("calibration needs x and y lists of the same length, at least 2")
    x = tuple(_number(v, "calibration.x") for v in xs)
    y = tuple(_number(v, "calibration.y") for v in ys)
    if any(b < a for a, b in pairwise(x)) or any(b < a for a, b in pairwise(y)):
        raise ModelFormatError("calibration points must be non-decreasing")
    if not all(0.0 <= v <= 1.0 for v in y):
        raise ModelFormatError("calibration values must be probabilities")
    return Isotonic(x, y)


# ---------- scorer ----------


@dataclass(frozen=True)
class Scorer:
    core: Trees | Logistic
    calibration: Isotonic
    n_features: int

    def raw(self, x: Features) -> float:
        """Probability before calibration."""
        if len(x) != self.n_features:
            raise ModelFormatError(f"expected {self.n_features} features, got {len(x)}")
        return self.core.raw(x)

    def probability(self, x: Features) -> float:
        return self.calibration.apply(self.raw(x))


def read_scorer(spec: Any, n_features: int) -> Scorer:
    if not isinstance(spec, Mapping):
        raise ModelFormatError("a scorer must be an object")
    kind = spec.get("kind")
    core: Trees | Logistic
    if kind == "gbt":
        core = _read_trees(spec, n_features)
    elif kind == "lr":
        core = _read_logistic(spec, n_features)
    else:
        raise ModelFormatError("scorer kind must be gbt or lr")
    return Scorer(core, read_calibration(spec.get("calibration")), n_features)
