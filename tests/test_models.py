import numpy as np
import pandas as pd

from pipeline.models.dixon_coles import DixonColes
from pipeline.models.elo import EloConfig, EloOutcomeModel, expected_home, run_elo

from synthetic import true_strengths


def test_elo_expected_is_symmetric():
    assert expected_home(1500, 1500, 0) == 0.5
    assert abs(expected_home(1600, 1500, 0) + expected_home(1500, 1600, 0) - 1) < 1e-12


def test_elo_pre_match_ratings_do_not_see_the_result(synthetic_results):
    """El rating 'antes del partido' no puede depender del resultado de ese partido."""
    res = synthetic_results
    pre, _, _ = run_elo(res, EloConfig())
    altered = res.copy()
    i = altered.index[len(altered) // 2]
    altered.loc[i, ["hg", "ag"]] = [9, 0]
    pre2, _, _ = run_elo(altered, EloConfig())
    assert pre.loc[i].equals(pre2.loc[i])
    later = altered.index[altered["kickoff"] > altered.loc[i, "kickoff"]]
    assert not pre.loc[later].equals(pre2.loc[later])


def test_elo_ranks_true_strength(synthetic_results):
    _, ratings, _ = run_elo(synthetic_results, EloConfig())
    truth = true_strengths()
    teams = list(ratings)
    strength = [truth[t][0] - truth[t][1] for t in teams]
    elo = [ratings[t] for t in teams]
    assert np.corrcoef(strength, elo)[0, 1] > 0.7


def test_elo_outcome_model_probabilities():
    rng = np.random.default_rng(0)
    d = rng.normal(0, 150, 3000)
    model_true = EloOutcomeModel(0.4, -1.0, 0.2)
    p = model_true.predict(d, np.zeros_like(d))
    y = np.array([rng.choice(3, p=pi) for pi in p])
    fitted = EloOutcomeModel.fit(d, np.zeros_like(d), y)
    assert abs(fitted.beta - 0.4) < 0.08
    probs = fitted.predict(np.array([1600.0]), np.array([1400.0]))
    assert np.isclose(probs.sum(), 1) and probs[0, 0] > probs[0, 2]


def test_dixon_coles_recovers_parameters(synthetic_results):
    ref = synthetic_results["kickoff"].max() + pd.Timedelta(days=1)
    dc = DixonColes.fit(synthetic_results, ref, ridge=0.1)
    assert 0.15 < dc.home < 0.35  # ventaja de local verdadera = 0.25
    truth = true_strengths()
    known = [t for t in dc.teams if t in truth]
    corr = np.corrcoef([truth[t][0] for t in known], [dc._params(t)[0] for t in known])[0, 1]
    assert corr > 0.8
    m = dc.score_matrix(known[0], known[1])
    assert np.isclose(m.sum(), 1.0) and (m >= 0).all()


def test_dixon_coles_ignores_future_matches(synthetic_results):
    res = synthetic_results
    ref = res["kickoff"].iloc[len(res) // 2]
    dc1 = DixonColes.fit(res, ref)
    altered = res.copy()
    altered.loc[altered["kickoff"] >= ref, "hg"] = 7
    dc2 = DixonColes.fit(altered, ref)
    np.testing.assert_allclose(dc1.attack, dc2.attack)


def test_dixon_coles_unknown_team_gets_weak_prior(synthetic_results):
    ref = synthetic_results["kickoff"].max()
    dc = DixonColes.fit(synthetic_results, ref)
    assert not dc.is_known("Recién Ascendido")
    strongest = max(dc.teams, key=lambda t: dc._params(t)[0] - dc._params(t)[1])
    lam, mu = dc.expected_goals(strongest, "Recién Ascendido")
    assert lam > mu
