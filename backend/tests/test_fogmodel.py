import math

import pytest

from foglink.engine.fogmodel import ModelFormatError, read_scorer

TREES = {
    "target": "below550",
    "kind": "trees",
    "link": "sigmoid",
    "aggregate": "sum",
    "base": -0.5,
    "split": "lt",
    "trees": [
        [
            {"feature": 0, "threshold": 2.0, "left": 1, "right": 2, "missing": "right"},
            {"leaf": 1.0},
            {"leaf": -1.0},
        ],
        [
            {"feature": 1, "threshold": 80.0, "left": 1, "right": 2, "missing": "left"},
            {"leaf": -0.25},
            {"leaf": 0.75},
        ],
    ],
}


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def test_tree_ensemble_sums_leaves_and_applies_the_link():
    s = read_scorer(TREES, 2)
    assert s.raw([1.0, 90.0]) == pytest.approx(sigmoid(-0.5 + 1.0 + 0.75), abs=1e-12)
    assert s.raw([3.0, 50.0]) == pytest.approx(sigmoid(-0.5 - 1.0 - 0.25), abs=1e-12)


def test_split_rule_on_the_threshold_itself():
    lt = read_scorer(TREES, 2)
    le = read_scorer({**TREES, "split": "le"}, 2)
    assert lt.raw([2.0, 90.0]) == pytest.approx(sigmoid(-0.5 - 1.0 + 0.75))
    assert le.raw([2.0, 90.0]) == pytest.approx(sigmoid(-0.5 + 1.0 + 0.75))


def test_missing_values_follow_the_stored_direction():
    s = read_scorer(TREES, 2)
    assert s.raw([None, None]) == pytest.approx(sigmoid(-0.5 - 1.0 - 0.25))
    assert s.raw([float("nan"), 90.0]) == pytest.approx(sigmoid(-0.5 - 1.0 + 0.75))


def test_mean_aggregate_and_identity_link():
    s = read_scorer({**TREES, "aggregate": "mean", "link": "identity", "base": 0.0}, 2)
    assert s.raw([1.0, 90.0]) == pytest.approx((1.0 + 0.75) / 2)


def test_logistic_with_standardisation():
    spec = {
        "target": "below200",
        "kind": "logistic",
        "intercept": -2.0,
        "coefficients": [0.5, -1.0],
        "mean": [10.0, 3.0],
        "scale": [2.0, 1.5],
    }
    s = read_scorer(spec, 2)
    z = -2.0 + 0.5 * (14.0 - 10.0) / 2.0 - 1.0 * (0.0 - 3.0) / 1.5
    assert s.probability([14.0, 0.0]) == pytest.approx(sigmoid(z), abs=1e-12)
    with pytest.raises(ModelFormatError):
        s.probability([None, 0.0])


def test_isotonic_calibration_interpolates_and_clamps():
    spec = {**TREES, "calibration": {"kind": "isotonic", "x": [0.1, 0.5, 0.9], "y": [0.0, 0.4, 0.8]}}
    s = read_scorer(spec, 2)
    raw = s.raw([1.0, 90.0])  # sigmoid(1.25) = 0.777300...
    assert s.probability([1.0, 90.0]) == pytest.approx(0.4 + 0.4 * (raw - 0.5) / 0.4, abs=1e-12)
    assert s.probability([3.0, 50.0]) == pytest.approx(0.0 + 0.4 * (sigmoid(-1.75) - 0.1) / 0.4, abs=1e-12)
    flat = read_scorer({**spec, "calibration": {"kind": "isotonic", "x": [0.9, 0.95], "y": [0.3, 0.6]}}, 2)
    assert flat.probability([3.0, 50.0]) == 0.3


def test_platt_calibration():
    s = read_scorer({**TREES, "calibration": {"kind": "platt", "a": 2.0, "b": -1.0}}, 2)
    raw = s.raw([1.0, 90.0])
    assert s.probability([1.0, 90.0]) == pytest.approx(sigmoid(2.0 * raw - 1.0), abs=1e-12)


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "forest"},
        {"link": "tanh"},
        {"split": "lte"},
        {"trees": []},
        {"trees": [[{"feature": 5, "threshold": 1.0, "left": 1, "right": 2}, {"leaf": 0}, {"leaf": 0}]]},
        {"trees": [[{"feature": 0, "threshold": 1.0, "left": 9, "right": 2}, {"leaf": 0}, {"leaf": 0}]]},
        {"trees": [[{"feature": 0, "threshold": float("inf"), "left": 1, "right": 2}, {"leaf": 0}, {"leaf": 0}]]},
        {"base": True},
        {"calibration": {"kind": "isotonic", "x": [0.5, 0.1], "y": [0.1, 0.2]}},
        {"calibration": {"kind": "isotonic", "x": [0.1, 0.5], "y": [0.1, 1.5]}},
        {"calibration": {"kind": "spline"}},
    ],
)
def test_malformed_model_is_refused(change):
    with pytest.raises(ModelFormatError):
        read_scorer({**TREES, **change}, 2)


def test_cycle_is_refused_at_scoring():
    spec = {**TREES, "trees": [[{"feature": 0, "threshold": 1.0, "left": 0, "right": 0}]]}
    s = read_scorer(spec, 2)
    with pytest.raises(ModelFormatError):
        s.raw([0.0, 0.0])
