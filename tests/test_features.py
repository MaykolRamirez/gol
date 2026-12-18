"""Pruebas contra la fuga de datos: nada calculado 'antes de' una fecha puede ver el futuro."""

import pandas as pd

from pipeline import features
from pipeline.models.elo import EloConfig, run_elo
from pipeline.predict import key_factors


def test_team_matches_only_uses_past(synthetic_results):
    res = synthetic_results
    cut = res["kickoff"].iloc[len(res) // 2]
    team = res["home"].iloc[len(res) // 2]
    df = features.team_matches(res, team, cut)
    assert (df["kickoff"] < cut).all()
    assert df["kickoff"].is_monotonic_decreasing


def test_key_factors_unchanged_when_future_changes(synthetic_results):
    res = synthetic_results
    i = len(res) // 2
    cut = res["kickoff"].iloc[i]
    home, away = res["home"].iloc[i], res["away"].iloc[i]
    _, ratings, _ = run_elo(res[res["kickoff"] < cut], EloConfig())
    before = key_factors(home, away, cut, res, ratings, EloConfig())
    altered = res.copy()
    altered.loc[altered["kickoff"] >= cut, ["hg", "ag"]] = [0, 5]
    after = key_factors(home, away, cut, altered, ratings, EloConfig())
    assert before == after


def test_streaks_and_record():
    df = pd.DataFrame({
        "result": ["W", "D", "W", "L", "W"], "gf": [2, 1, 3, 0, 1], "ga": [0, 1, 1, 2, 0],
    })
    assert features.unbeaten_streak(df) == 3
    assert features.winless_streak(df) == 0
    r = features.record(df)
    assert (r.won, r.drawn, r.lost, r.points) == (3, 1, 1, 10)
    assert features.form_string(df) == "WDWLW"
