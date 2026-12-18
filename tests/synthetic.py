"""Genera CSV con el formato de football-data.co.uk a partir de un modelo conocido.

Sirve para probar el pipeline de punta a punta sin red y para comprobar que los
modelos recuperan parámetros verdaderos. Los datos son inventados: nunca se publican.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

TEAMS = [f"Team {chr(65 + i)}" for i in range(24)]  # Team A ... Team X


def true_strengths(seed: int = 7) -> dict[str, tuple[float, float]]:
    rng = np.random.default_rng(seed)
    att = rng.normal(0, 0.3, len(TEAMS))
    dfn = -0.7 * att + rng.normal(0, 0.12, len(TEAMS))
    return {t: (float(a), float(d)) for t, a, d in zip(TEAMS, att, dfn, strict=True)}


def _round_robin(teams: list[str]) -> list[list[tuple[str, str]]]:
    t = list(teams)
    n = len(t)
    rounds = []
    for r in range(n - 1):
        pairs = [(t[i], t[n - 1 - i]) for i in range(n // 2)]
        rounds.append([(a, b) if r % 2 == 0 else (b, a) for a, b in pairs])
        t = [t[0], t[-1], *t[1:-1]]
    return rounds + [[(b, a) for a, b in rnd] for rnd in rounds]


def _odds(lam: float, mu: float, margin: float = 1.05) -> tuple[float, float, float]:
    g = np.arange(11)
    from scipy.stats import poisson

    m = np.outer(poisson.pmf(g, lam), poisson.pmf(g, mu))
    p = np.array([np.tril(m, -1).sum(), np.trace(m), np.triu(m, 1).sum()])
    p = p / p.sum()
    return tuple(round(1 / (x * margin), 2) for x in p)  # type: ignore[return-value]


def generate(
    root: Path, first_season: int, now: datetime, code: str = "E0", home: float = 0.25, seed: int = 1
) -> None:
    rng = np.random.default_rng(seed)
    strengths = true_strengths()
    raw = root / "data" / "raw" / "football_data_couk"
    raw.mkdir(parents=True, exist_ok=True)
    league = TEAMS[:20]
    pool = TEAMS[20:]
    current = now.year if now.month >= 7 else now.year - 1
    fixtures_rows = []
    for season in range(first_season, current + 1):
        rows = []
        start = datetime(season, 8, 10, 15, 0)
        for r, rnd in enumerate(_round_robin(league)):
            day = start + timedelta(days=7 * r)
            for h, a in rnd:
                ah, dh = strengths[h]
                aa, da = strengths[a]
                lam, mu = np.exp(home + ah + da), np.exp(aa + dh)
                oh, od, oa = _odds(lam, mu)
                row = {
                    "Div": code, "Date": day.strftime("%d/%m/%Y" if season >= 2018 else "%d/%m/%y"),
                    "Time": day.strftime("%H:%M"), "HomeTeam": h, "AwayTeam": a,
                    "B365H": oh, "B365D": od, "B365A": oa,
                }
                if day < now.replace(tzinfo=None) - timedelta(hours=3):
                    row.update(FTHG=int(rng.poisson(lam)), FTAG=int(rng.poisson(mu)),
                               PSCH=oh, PSCD=od, PSCA=oa)
                    rows.append(row)
                elif day < now.replace(tzinfo=None) + timedelta(days=15):
                    fixtures_rows.append(row)
        code_s = f"{season % 100:02d}{(season + 1) % 100:02d}"
        pd.DataFrame(rows).to_csv(raw / f"{code}_{code_s}.csv", index=False)
        # cambio de temporada: 3 descienden y 3 ascienden
        out = list(rng.choice(league, 3, replace=False))
        league = [t for t in league if t not in out] + pool[:3]
        pool = pool[3:] + out
    pd.DataFrame(fixtures_rows).to_csv(raw / "fixtures.csv", index=False)
