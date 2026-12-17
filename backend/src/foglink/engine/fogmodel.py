"""Evaluator for the exported fog probability model (data/out/fog_model.json). Standard library only.

The model file holds one scorer per target (visibility below 550 m, below 200 m). A scorer is either a tree ensemble
or a logistic regression, followed by an optional calibration map. This module only reads and evaluates what the
file says; it never fits, adjusts or invents anything. Plain code turns features into a number, and the number is
labelled as a model estimate wherever it is shown.

Scorer shapes read here:

    {"kind": "trees", "link": "sigmoid" | "identity", "aggregate": "sum" | "mean", "base": 0.0,
     "split": "lt" | "le",                      # go left when value < threshold ("lt") or <= ("le")
     "trees": [[{"feature": 0, "threshold": 1.5, "left": 1, "right": 2, "missing": "left"},
                {"leaf": 0.2}, {"leaf": -0.1}], ...]}

    {"kind": "logistic", "intercept": -1.2, "coefficients": [0.3, ...],
     "mean": [...], "scale": [...]}             # optional standardisation: (x - mean) / scale

    calibration: {"kind": "isotonic", "x": [...], "y": [...]}   # linear between points, flat outside
               | {"kind": "platt", "a": 1.0, "b": 0.0}         # 1 / (1 + exp(-(a * p + b)))
               | absent                                         # the raw score is the probability
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any


class ModelFormatError(ValueError):
    """The model file does not have a shape this evaluator can read. The model is then not used at all."""


Features = Sequence[float | None]  # None means missing


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ModelFormatError(f"{what} must be a finite number")
    return float(value)


def _index(value: Any, size: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < size:
        raise ModelFormatError(f"{what} must be an index below {size}")
    return value


# ---------- trees ----------


@dataclass(frozen=True)
class _Node:
    feature: int = -1
    threshold: float = 0.0
    left: int = -1
    right: int = -1
    missing_left: bool = True
    leaf: float | None = None


@dataclass(frozen=True)
class TreeEnsemble:
    trees: tuple[tuple[_Node, ...], ...]
    link: str
    aggregate: str
    base: float
    strict: bool  # True: left when value < threshold; False: left when value <= threshold
    n_features: int

    def raw(self, x: Features) -> float:
        total = 0.0
        for tree in self.trees:
            node = tree[0]
            steps = 0
            while node.leaf is None:
                value = x[node.feature]
                if value is None or (isinstance(value, float) and math.isnan(value)):
                    go_left = node.missing_left
                else:
                    go_left = value < node.threshold if self.strict else value <= node.threshold
                node = tree[node.left if go_left else node.right]
                steps += 1
                if steps > len(tree):
                    raise ModelFormatError("tree has a cycle")
            total += node.leaf
        if self.aggregate == "mean":
            total /= len(self.trees)
        return self.base + total

    def score(self, x: Features) -> float:
        r = self.raw(x)
        return _sigmoid(r) if self.link == "sigmoid" else r


def _read_tree(nodes: Any, n_features: int, where: str) -> tuple[_Node, ...]:
    if not isinstance(nodes, list) or not nodes:
        raise ModelFormatError(f"{where} must be a non-empty list of nodes")
    out: list[_Node] = []
    for k, n in enumerate(nodes):
        if not isinstance(n, Mapping):
            raise ModelFormatError(f"{where}[{k}] must be an object")
        if "leaf" in n:
            out.append(_Node(leaf=_number(n["leaf"], f"{where}[{k}].leaf")))
            continue
        missing = n.get("missing", "left")
        if missing not in ("left", "right"):
            raise ModelFormatError(f"{where}[{k}].missing must be left or right")
        out.append(
            _Node(
                feature=_index(n.get("feature"), n_features, f"{where}[{k}].feature"),
                threshold=_number(n.get("threshold"), f"{where}[{k}].threshold"),
                left=_index(n.get("left"), len(nodes), f"{where}[{k}].left"),
                right=_index(n.get("right"), len(nodes), f"{where}[{k}].right"),
                missing_left=missing == "left",
            )
        )
    return tuple(out)


def _read_trees(spec: Mapping[str, Any], n_features: int) -> TreeEnsemble:
    link, aggregate, split = spec.get("link", "sigmoid"), spec.get("aggregate", "sum"), spec.get("split", "lt")
    if link not in ("sigmoid", "identity"):
        raise ModelFormatError("link must be sigmoid or identity")
    if aggregate not in ("sum", "mean"):
        raise ModelFormatError("aggregate must be sum or mean")
    if split not in ("lt", "le"):
        raise ModelFormatError("split must be lt or le")
    trees = spec.get("trees")
    if not isinstance(trees, list) or not trees:
        raise ModelFormatError("trees must be a non-empty list")
    return TreeEnsemble(
        trees=tuple(_read_tree(t, n_features, f"trees[{i}]") for i, t in enumerate(trees)),
        link=link,
        aggregate=aggregate,
        base=_number(spec.get("base", 0.0), "base"),
        strict=split == "lt",
        n_features=n_features,
    )


# ---------- logistic ----------


@dataclass(frozen=True)
class Logistic:
    intercept: float
    coefficients: tuple[float, ...]
    mean: tuple[float, ...] | None
    scale: tuple[float, ...] | None

    def raw(self, x: Features) -> float:
        z = self.intercept
        for i, c in enumerate(self.coefficients):
            value = x[i]
            if value is None or math.isnan(value):
                raise ModelFormatError("a logistic model cannot score a missing feature")
            if self.mean is not None and self.scale is not None:
                value = (value - self.mean[i]) / self.scale[i]
            z += c * value
        return z

    def score(self, x: Features) -> float:
        return _sigmoid(self.raw(x))


def _numbers(values: Any, size: int, what: str) -> tuple[float, ...]:
    if not isinstance(values, list) or len(values) != size:
        raise ModelFormatError(f"{what} must be a list of {size} numbers")
    return tuple(_number(v, f"{what}[{i}]") for i, v in enumerate(values))


def _read_logistic(spec: Mapping[str, Any], n_features: int) -> Logistic:
    coefficients = _numbers(spec.get("coefficients"), n_features, "coefficients")
    mean = _numbers(spec["mean"], n_features, "mean") if spec.get("mean") is not None else None
    scale = _numbers(spec["scale"], n_features, "scale") if spec.get("scale") is not None else None
    if (mean is None) != (scale is None):
        raise ModelFormatError("mean and scale come together")
    if scale is not None and any(s == 0 for s in scale):
        raise ModelFormatError("scale must not be zero")
    return Logistic(_number(spec.get("intercept"), "intercept"), coefficients, mean, scale)


# ---------- calibration ----------


@dataclass(frozen=True)
class Calibration:
    kind: str  # "none", "isotonic", "platt"
    x: tuple[float, ...] = ()
    y: tuple[float, ...] = ()
    a: float = 1.0
    b: float = 0.0

    def apply(self, p: float) -> float:
        if self.kind == "platt":
            return _sigmoid(self.a * p + self.b)
        if self.kind == "isotonic":
            xs, ys = self.x, self.y
            if p <= xs[0]:
                return ys[0]
            if p >= xs[-1]:
                return ys[-1]
            j = bisect_right(xs, p)
            x0, x1, y0, y1 = xs[j - 1], xs[j], ys[j - 1], ys[j]
            return y0 if x1 == x0 else y0 + (y1 - y0) * (p - x0) / (x1 - x0)
        return p


def _read_calibration(spec: Any) -> Calibration:
    if spec is None:
        return Calibration("none")
    if not isinstance(spec, Mapping):
        raise ModelFormatError("calibration must be an object")
    kind = spec.get("kind")
    if kind == "platt":
        a, b = _number(spec.get("a"), "calibration.a"), _number(spec.get("b"), "calibration.b")
        return Calibration("platt", a=a, b=b)
    if kind == "isotonic":
        xs, ys = spec.get("x"), spec.get("y")
        if not isinstance(xs, list) or not isinstance(ys, list) or len(xs) != len(ys) or len(xs) < 2:
            raise ModelFormatError("isotonic calibration needs x and y lists of the same length, at least 2")
        x = tuple(_number(v, "calibration.x") for v in xs)
        y = tuple(_number(v, "calibration.y") for v in ys)
        if any(b < a for a, b in pairwise(x)) or any(b < a for a, b in pairwise(y)):
            raise ModelFormatError("isotonic calibration points must be non-decreasing")
        if not all(0.0 <= v <= 1.0 for v in y):
            raise ModelFormatError("isotonic calibration values must be probabilities")
        return Calibration("isotonic", x=x, y=y)
    raise ModelFormatError("calibration kind must be isotonic or platt")


# ---------- scorer ----------


@dataclass(frozen=True)
class Scorer:
    target: str
    core: TreeEnsemble | Logistic
    calibration: Calibration

    def raw(self, x: Features) -> float:
        return self.core.score(x)

    def probability(self, x: Features) -> float:
        p = self.calibration.apply(self.core.score(x))
        return min(1.0, max(0.0, p))


def read_scorer(spec: Any, n_features: int) -> Scorer:
    if not isinstance(spec, Mapping):
        raise ModelFormatError("a scorer must be an object")
    target = spec.get("target")
    if not isinstance(target, str) or not target:
        raise ModelFormatError("scorer target must be a name")
    kind = spec.get("kind")
    core: TreeEnsemble | Logistic
    if kind == "trees":
        core = _read_trees(spec, n_features)
    elif kind == "logistic":
        core = _read_logistic(spec, n_features)
    else:
        raise ModelFormatError("scorer kind must be trees or logistic")
    return Scorer(target, core, _read_calibration(spec.get("calibration")))
