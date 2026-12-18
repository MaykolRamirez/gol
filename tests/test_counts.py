import numpy as np
import pandas as pd

from pipeline.markets import count_markets, goal_markets, half_time_markets, implied_two_way
from pipeline.models.counts import POISSON_LIMIT, TeamCountModel

from synthetic import true_strengths


def _fit(results, key, h, a, ref=None):
    ref = ref if ref is not None else results["kickoff"].max() + pd.Timedelta(days=1)
    return TeamCountModel.fit(key, results, h, a, ref)


def test_corners_model_recovers_structure(synthetic_results):
    model = _fit(synthetic_results, "corners", "corners_h", "corners_a")
    assert model is not None
    # en los datos sintéticos los córners dependen del ataque verdadero de cada equipo
    truth = true_strengths()
    known = [t for t in model.teams if t in truth]
    fitted = [model.attack[model.teams.index(t)] for t in known]
    corr = np.corrcoef([truth[t][0] for t in known], fitted)[0, 1]
    assert corr > 0.6
    assert 0.0 < model.home < 0.25  # ventaja de local verdadera = 0.1
    # los córners se generaron sobredispersos (r = 8)
    assert 3 < model.r < 30
    mh, ma = model.expected(known[0], known[1])
    assert 2 < mh < 12 and 2 < ma < 12


def test_cards_and_half_time(synthetic_results):
    cards = _fit(synthetic_results, "yellow_cards", "yellow_h", "yellow_a")
    assert cards.home < 0  # en los datos sintéticos el visitante recibe más amarillas
    ht = _fit(synthetic_results, "first_half_goals", "ht_hg", "ht_ag")
    assert ht.r >= 50 or ht.r == POISSON_LIMIT  # los goles al descanso son ~Poisson


def test_count_model_never_sees_the_future(synthetic_results):
    res = synthetic_results
    ref = res["kickoff"].iloc[len(res) // 2]
    m1 = _fit(res, "corners", "corners_h", "corners_a", ref)
    altered = res.copy()
    altered.loc[altered["kickoff"] >= ref, "corners_h"] = 30
    m2 = _fit(altered, "corners", "corners_h", "corners_a", ref)
    np.testing.assert_allclose(m1.attack, m2.attack)
    assert m1.r == m2.r


def test_count_model_without_data_returns_none(synthetic_results):
    empty = synthetic_results.assign(corners_h=np.nan)
    assert _fit(empty, "corners", "corners_h", "corners_a") is None


def test_count_markets_are_consistent(synthetic_results):
    model = _fit(synthetic_results, "corners", "corners_h", "corners_a")
    t = model.teams
    ph, pa, total = model.distributions(t[0], t[1])
    assert np.isclose(total.sum(), 1.0, atol=1e-6)
    mh, ma = model.expected(t[0], t[1])
    mk = count_markets(ph, pa, total, mh, ma)
    lo, hi = mk["range80"]
    assert lo <= mk["expected"]["total"] <= hi
    overs = [ln["over"] for ln in mk["lines"]]
    assert overs == sorted(overs, reverse=True)  # más línea → menos probabilidad de superarla
    assert abs(sum(mk["most"].values()) - 1) < 1e-3


def test_goal_markets_add_up():
    from pipeline.models.dixon_coles import DixonColes

    dc = DixonColes(["A", "B"], np.array([0.2, -0.2]), np.array([-0.1, 0.1]), 0.25, -0.05)
    m = dc.score_matrix("A", "B")
    g = goal_markets(m)
    dist = sum(p for _, p in g["total_goals"]["distribution"])
    assert abs(dist - 1) < 1e-3
    dc_ = g["double_chance"]
    assert abs(dc_["1X"] + dc_["X2"] + dc_["12"] - 2) < 1e-3
    assert g["win_to_nil"]["home"] <= g["clean_sheet"]["home"]
    assert g["btts_and_over_2_5"] <= g["btts"]
    assert g["margin"]["home_by_2plus"] < g["double_chance"]["12"]
    ht = half_time_markets(np.array([0.6, 0.3, 0.1]), np.array([0.7, 0.25, 0.05]))
    assert abs(sum(ht["probs"].values()) - 1) < 1e-3
    assert abs(ht["goal_in_first_half"] - (1 - 0.42)) < 1e-6


def test_two_way_odds():
    assert abs(implied_two_way(1.9, 1.9) - 0.5) < 1e-9
    assert implied_two_way(float("nan"), 2.0) is None
