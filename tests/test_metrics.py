import math

import numpy as np

from pipeline import metrics
from pipeline.markets import btts_prob, implied_probs, outcome_probs, over_prob, top_scores


def test_metrics_known_values():
    y = np.array([0, 1, 2])
    uniform = np.full((3, 3), 1 / 3)
    assert math.isclose(metrics.log_loss(uniform, y), math.log(3), rel_tol=1e-9)
    perfect = np.eye(3)
    assert metrics.log_loss(perfect, y) < 1e-9
    assert metrics.brier(perfect, y) == 0
    assert metrics.rps(perfect, y) == 0
    # RPS castiga más equivocarse "lejos": predecir visita cuando gana el local
    near = metrics.rps(np.array([[0, 1, 0]]), np.array([0]))
    far = metrics.rps(np.array([[0, 0, 1]]), np.array([0]))
    assert far > near


def test_calibration_bins_cover_all_predictions():
    rng = np.random.default_rng(0)
    p = rng.dirichlet([2, 1, 1], 500)
    y = np.array([rng.choice(3, p=pi) for pi in p])
    cal = metrics.calibration(p, y)
    assert sum(b["count"] for b in cal) == 1500
    # con datos generados por el propio modelo, la calibración debe ser buena
    for b in cal:
        if b["count"] > 100:
            assert abs(b["predicted"] - b["observed"]) < 0.08


def test_markets_from_matrix():
    m = np.zeros((4, 4))
    m[1, 0] = 0.5  # 1-0
    m[1, 1] = 0.3  # 1-1
    m[2, 2] = 0.2  # 2-2
    np.testing.assert_allclose(outcome_probs(m), [0.5, 0.5, 0.0])
    assert math.isclose(over_prob(m), 0.2)
    assert math.isclose(btts_prob(m), 0.5)
    assert top_scores(m, 1) == [("1-0", 0.5)]


def test_implied_probs_remove_margin():
    p = implied_probs(2.0, 3.4, 3.8)
    assert math.isclose(p.sum(), 1.0)
    assert implied_probs(float("nan"), 3, 3) is None
