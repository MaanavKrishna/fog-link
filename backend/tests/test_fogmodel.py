import importlib.util
import math
import random
from pathlib import Path
from typing import Any

import pytest

from foglink.engine.fogmodel import ModelFormatError, read_scorer

CAL = {"x": [0.0, 1.0], "y": [0.0, 1.0]}
GBT = {
    "kind": "gbt",
    "baseline": -0.5,
    "trees": [
        [
            {"leaf": False, "feature": 0, "threshold": 2.0, "left": 1, "right": 2, "missingLeft": False},
            {"leaf": True, "value": 1.0},
            {"leaf": True, "value": -1.0},
        ],
        [
            {"leaf": False, "feature": 1, "threshold": 80.0, "left": 1, "right": 2, "missingLeft": True},
            {"leaf": True, "value": -0.25},
            {"leaf": True, "value": 0.75},
        ],
    ],
    "calibration": CAL,
}
NAN = float("nan")


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def test_trees_sum_leaves_and_split_left_on_equal() -> None:
    s = read_scorer(GBT, 2)
    assert s.raw([1.0, 90.0]) == pytest.approx(sigmoid(-0.5 + 1.0 + 0.75), abs=1e-15)
    assert s.raw([2.0, 80.0]) == pytest.approx(sigmoid(-0.5 + 1.0 - 0.25), abs=1e-15)  # <= goes left
    assert s.raw([NAN, None]) == pytest.approx(sigmoid(-0.5 - 1.0 - 0.25), abs=1e-15)


def test_logistic_imputes_medians_adds_indicators_and_standardises() -> None:
    spec = {
        "kind": "lr",
        "medians": [10.0, 3.0],
        "missingIndicatorColumns": [1],
        "intercept": -2.0,
        "coef": [0.5, -1.0, 0.8],
        "mean": [10.0, 3.0, 0.1],
        "scale": [2.0, 1.5, 0.3],
        "calibration": CAL,
    }
    s = read_scorer(spec, 2)
    z = -2.0 + 0.5 * (14 - 10) / 2 + -1.0 * (3 - 3) / 1.5 + 0.8 * (1 - 0.1) / 0.3
    assert s.raw([14.0, NAN]) == pytest.approx(sigmoid(z), abs=1e-15)


def test_isotonic_interpolates_and_clamps() -> None:
    s = read_scorer({**GBT, "calibration": {"x": [0.1, 0.5, 0.5, 0.9], "y": [0.0, 0.2, 0.4, 0.8]}}, 2)
    raw = s.raw([1.0, 90.0])
    assert s.probability([1.0, 90.0]) == pytest.approx(0.4 + 0.4 * (raw - 0.5) / 0.4, abs=1e-15)
    low = read_scorer({**GBT, "calibration": {"x": [0.9, 0.95], "y": [0.3, 0.6]}}, 2)
    assert low.probability([3.0, 50.0]) == 0.3


def test_wrong_feature_count_is_refused() -> None:
    with pytest.raises(ModelFormatError):
        read_scorer(GBT, 2).raw([1.0])


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "trees"},
        {"baseline": True},
        {"trees": []},
        {"trees": [[{"leaf": "no"}]]},
        {"trees": [[{"leaf": False, "feature": 5, "threshold": 1, "left": 1, "right": 2, "missingLeft": True}]]},
        {"trees": [[{"leaf": False, "feature": 0, "threshold": 1, "left": 9, "right": 0, "missingLeft": True}]]},
        {"trees": [[{"leaf": False, "feature": 0, "threshold": 1, "left": 0, "right": 0}]]},
        {"trees": [[{"leaf": True, "value": float("inf")}]]},
        {"calibration": None},
        {"calibration": {"x": [0.5, 0.1], "y": [0.1, 0.2]}},
        {"calibration": {"x": [0.1, 0.5], "y": [0.1, 1.5]}},
    ],
)
def test_malformed_model_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ModelFormatError):
        read_scorer({**GBT, **change}, 2)


def test_a_cycle_is_refused_when_walked() -> None:
    looped = {
        **GBT,
        "trees": [[{"leaf": False, "feature": 0, "threshold": 1, "left": 0, "right": 0, "missingLeft": True}]],
    }
    with pytest.raises(ModelFormatError):
        read_scorer(looped, 2).raw([0.0, 0.0])


# ---------- parity with the data pipeline's reference implementation ----------

REFERENCE = Path(__file__).resolve().parents[2] / "data" / "build" / "fog_model_reference.py"


def _reference() -> Any:
    if not REFERENCE.exists():
        pytest.skip("data pipeline reference implementation not present")
    spec = importlib.util.spec_from_file_location("fog_model_reference", REFERENCE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _random_tree(rng: random.Random, n: int, depth: int) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []

    def grow(d: int) -> int:
        i = len(nodes)
        nodes.append({})
        if d == 0 or rng.random() < 0.2:
            nodes[i] = {"leaf": True, "value": rng.uniform(-0.6, 0.6)}
        else:
            node = {
                "leaf": False,
                "feature": rng.randrange(n),
                "threshold": rng.uniform(-2, 2),
                "missingLeft": rng.random() < 0.5,
            }
            node["left"] = grow(d - 1)
            node["right"] = grow(d - 1)
            nodes[i] = node
        return i

    grow(depth)
    return nodes


def _calibration(rng: random.Random) -> dict[str, Any]:
    x = sorted(rng.random() for _ in range(12))
    y = sorted(rng.random() for _ in range(12))
    x[4] = x[5]  # a repeated breakpoint, as isotonic fits produce
    return {"x": x, "y": y}


def test_matches_the_reference_bit_for_bit_on_random_models() -> None:
    ref = _reference()
    rng = random.Random(7)
    n = 9
    for trial in range(40):
        if trial % 2:
            model = {
                "kind": "gbt",
                "baseline": rng.uniform(-3, 1),
                "trees": [_random_tree(rng, n, 4) for _ in range(30)],
                "calibration": _calibration(rng),
            }
        else:
            cols = sorted(rng.sample(range(n), 3))
            w = n + len(cols)
            model = {
                "kind": "lr",
                "medians": [rng.uniform(-1, 1) for _ in range(n)],
                "missingIndicatorColumns": cols,
                "intercept": rng.uniform(-3, 1),
                "coef": [rng.uniform(-1, 1) for _ in range(w)],
                "mean": [rng.uniform(-1, 1) for _ in range(w)],
                "scale": [rng.uniform(0.2, 2) for _ in range(w)],
                "calibration": _calibration(rng),
            }
        mine = read_scorer(model, n)
        for _ in range(50):
            x = [NAN if rng.random() < 0.15 else rng.uniform(-2.5, 2.5) for _ in range(n)]
            assert mine.raw(x) == ref.predict_raw(model, x)
            assert mine.probability(x) == ref.predict(model, x)
