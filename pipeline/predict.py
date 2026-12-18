"""Predicciones para los próximos partidos y factores explicativos en lenguaje simple."""

from __future__ import annotations

import pandas as pd

from . import features
from .markets import btts_prob, implied_probs, outcome_probs, over_prob, top_scores
from .models.dixon_coles import DixonColes
from .models.elo import EloConfig


def predict_fixtures(
    fixtures: pd.DataFrame,
    results: pd.DataFrame,
    dc: DixonColes,
    elo: dict[str, float],
    elo_cfg: EloConfig,
    league_name: str,
) -> list[dict]:
    out = []
    for row in fixtures.itertuples():
        matrix = dc.score_matrix(row.home, row.away)
        p = [float(v) for v in outcome_probs(matrix)]
        lam, mu = dc.expected_goals(row.home, row.away)
        market = implied_probs(row.odds_h, row.odds_d, row.odds_a)
        notes = [
            f"{t} no tiene historial reciente en la liga: se asume el nivel de un ascendido."
            for t in (row.home, row.away) if not dc.is_known(t)
        ]
        out.append({
            "id": row.match_id,
            "league": row.league,
            "league_name": league_name,
            "kickoff": row.kickoff.isoformat().replace("+00:00", "Z"),
            "home": row.home,
            "away": row.away,
            "probs": {"home": round(p[0], 4), "draw": round(p[1], 4), "away": round(p[2], 4)},
            "expected_goals": {"home": round(lam, 2), "away": round(mu, 2)},
            "top_scores": top_scores(matrix, 5),
            "over_2_5": round(over_prob(matrix, 2.5), 4),
            "btts": round(btts_prob(matrix), 4),
            "elo": {
                "home": round(elo.get(row.home, elo_cfg.initial)),
                "away": round(elo.get(row.away, elo_cfg.initial)),
            },
            "market": None if market is None else {
                "home": round(market[0], 4), "draw": round(market[1], 4),
                "away": round(market[2], 4),
            },
            "key_factors": key_factors(row.home, row.away, row.kickoff, results, elo, elo_cfg),
            "notes": notes,
        })
    return out


def key_factors(
    home: str, away: str, kickoff: pd.Timestamp, results: pd.DataFrame,
    elo: dict[str, float], cfg: EloConfig, max_items: int = 4,
) -> list[str]:
    """Reglas simples y verificables; solo se muestran cuando la señal es clara."""
    facts: list[tuple[float, str]] = []  # (relevancia, texto)

    eh, ea = elo.get(home, cfg.initial), elo.get(away, cfg.initial)
    diff = eh - ea
    if abs(diff) >= 50:
        better = home if diff > 0 else away
        facts.append((abs(diff) / 50, f"{better} tiene {abs(diff):.0f} puntos Elo más que su rival"))

    h_home = features.team_matches(results, home, kickoff, venue="home").head(8)
    a_away = features.team_matches(results, away, kickoff, venue="away").head(8)
    if len(h_home) >= 5:
        streak = features.unbeaten_streak(h_home)
        if streak >= 5:
            facts.append((streak / 3, f"{home} lleva {streak} partidos sin perder en casa"))
        winless = features.winless_streak(h_home)
        if winless >= 4:
            facts.append((winless / 3, f"{home} no gana en sus últimos {winless} partidos de local"))
    if len(a_away) >= 5:
        streak = features.unbeaten_streak(a_away)
        if streak >= 5:
            facts.append((streak / 3, f"{away} lleva {streak} partidos sin perder de visita"))
        winless = features.winless_streak(a_away)
        if winless >= 5:
            facts.append((winless / 3, f"{away} no gana en sus últimos {winless} partidos de visita"))

    for team in (home, away):
        last5 = features.team_matches(results, team, kickoff).head(5)
        if len(last5) == 5:
            pts = features.record(last5).points
            if pts >= 12:
                facts.append((pts / 6, f"{team} en gran forma: {pts} de 15 puntos en sus últimos 5"))
            elif pts <= 3:
                facts.append(((15 - pts) / 6, f"{team} en mala racha: {pts} de 15 puntos en sus últimos 5"))

    rest_h = features.rest_days(results, home, kickoff)
    rest_a = features.rest_days(results, away, kickoff)
    if rest_h is not None and rest_a is not None and abs(rest_h - rest_a) >= 3 and min(rest_h, rest_a) <= 4:
        tired = home if rest_h < rest_a else away
        facts.append((1.5, f"{tired} tuvo {min(rest_h, rest_a):.0f} días de descanso (el rival, "
                           f"{max(rest_h, rest_a):.0f}); solo se cuentan partidos de liga"))

    facts.sort(key=lambda f: f[0], reverse=True)
    return [text for _, text in facts[:max_items]]
