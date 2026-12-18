"""Rating Elo con ventaja de localía, ajuste por diferencia de goles y cambio de temporada.

Para evitar fuga de datos, `run_elo` guarda para cada partido el rating de ambos equipos
ANTES de jugarse (`elo_home`, `elo_away`); el rating solo se actualiza después.

Entre temporadas:
- cada rating vuelve una fracción hacia la media (`season_regress`);
- un equipo nuevo (ascendido) hereda la media de los equipos que dejaron la liga
  (descendidos), porque suele tener un nivel parecido. Si no hay referencia, usa
  media + `promoted_default_offset`.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit


@dataclass(frozen=True)
class EloConfig:
    k: float = 20.0
    home_adv: float = 60.0
    initial: float = 1500.0
    season_regress: float = 0.25
    promoted_default_offset: float = -80.0


def expected_home(r_home: float, r_away: float, home_adv: float) -> float:
    return 1.0 / (1.0 + 10 ** (-(r_home + home_adv - r_away) / 400.0))


def goal_multiplier(goal_diff: int) -> float:
    """Multiplicador del World Football Elo: las goleadas mueven más el rating."""
    gd = abs(goal_diff)
    if gd <= 1:
        return 1.0
    if gd == 2:
        return 1.5
    return 1.75 + (gd - 3) / 8.0


def run_elo(matches: pd.DataFrame, cfg: EloConfig) -> tuple[pd.DataFrame, dict[str, float], pd.DataFrame]:
    """Recorre los partidos en orden cronológico.

    Devuelve:
        pre: DataFrame alineado con `matches` con columnas elo_home, elo_away (antes del partido)
        ratings: rating final de cada equipo
        history: filas (team, kickoff, elo) con el rating de cada equipo tras cada partido
    """
    m = matches.sort_values("kickoff")
    ratings: dict[str, float] = {}
    elo_home = np.empty(len(m))
    elo_away = np.empty(len(m))
    history: list[tuple[str, pd.Timestamp, float]] = []

    season_teams = m.groupby("season")["home"].agg(lambda s: set(s)).to_dict()
    for season, teams in list(season_teams.items()):
        season_teams[season] = teams | set(m.loc[m["season"] == season, "away"])

    current_season = None
    prev_teams: set[str] = set()
    for i, row in enumerate(m.itertuples(index=False)):
        if row.season != current_season:
            teams = season_teams[row.season]
            _new_season(ratings, prev_teams, teams, cfg)
            prev_teams = teams
            current_season = row.season
        rh, ra = ratings[row.home], ratings[row.away]
        elo_home[i], elo_away[i] = rh, ra
        exp_h = expected_home(rh, ra, cfg.home_adv)
        score = 1.0 if row.hg > row.ag else 0.5 if row.hg == row.ag else 0.0
        delta = cfg.k * goal_multiplier(row.hg - row.ag) * (score - exp_h)
        ratings[row.home] = rh + delta
        ratings[row.away] = ra - delta
        history.append((row.home, row.kickoff, ratings[row.home]))
        history.append((row.away, row.kickoff, ratings[row.away]))

    pre = pd.DataFrame({"elo_home": elo_home, "elo_away": elo_away}, index=m.index).loc[
        matches.index
    ]
    hist = pd.DataFrame(history, columns=["team", "kickoff", "elo"])
    return pre, ratings, hist


def _new_season(ratings: dict[str, float], prev: set[str], teams: set[str], cfg: EloConfig) -> None:
    if ratings:
        mean = float(np.mean([ratings[t] for t in prev])) if prev else cfg.initial
        for t in list(ratings):
            ratings[t] = ratings[t] + cfg.season_regress * (mean - ratings[t])
        left = [ratings[t] for t in prev - teams if t in ratings]
        newcomer = float(np.mean(left)) if left else mean + cfg.promoted_default_offset
    else:
        newcomer = cfg.initial
    for t in teams:
        if t not in ratings or t not in prev:
            # un equipo que vuelve tras años fuera también parte del nivel de "ascendido"
            ratings[t] = newcomer if ratings else cfg.initial


@dataclass
class EloOutcomeModel:
    """Logit ordinal: convierte la diferencia de Elo en probabilidades 1X2.

    P(visita) = σ(c1 - β·d) ;  P(visita o empate) = σ(c2 - β·d) ;  d = (elo_home - elo_away)/100
    Los cortes c1 < c2 capturan la ventaja de local y la tasa de empates de la liga.
    """

    beta: float
    c1: float
    c2: float

    def predict(self, elo_home: np.ndarray, elo_away: np.ndarray) -> np.ndarray:
        d = (np.asarray(elo_home) - np.asarray(elo_away)) / 100.0
        p_away = expit(self.c1 - self.beta * d)
        p_not_home = expit(self.c2 - self.beta * d)
        return np.column_stack([1 - p_not_home, p_not_home - p_away, p_away])

    @classmethod
    def fit(cls, elo_home: np.ndarray, elo_away: np.ndarray, outcome: np.ndarray) -> EloOutcomeModel:
        d = (np.asarray(elo_home) - np.asarray(elo_away)) / 100.0
        y = np.asarray(outcome)

        def nll(theta: np.ndarray) -> float:
            beta, c1, log_gap = theta
            model = cls(beta, c1, c1 + np.exp(log_gap))
            p = model.predict(d * 100.0, np.zeros_like(d))
            return -float(np.sum(np.log(np.clip(p[np.arange(len(y)), y], 1e-12, 1.0))))

        res = minimize(nll, x0=np.array([0.3, -1.0, 0.0]), method="L-BFGS-B")
        beta, c1, log_gap = res.x
        return cls(float(beta), float(c1), float(c1 + np.exp(log_gap)))
