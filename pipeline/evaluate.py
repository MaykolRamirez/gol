"""Backtesting walk-forward y evaluación de las predicciones publicadas.

Walk-forward: para cada bloque semanal de una temporada de prueba, Dixon-Coles se
ajusta solo con partidos jugados antes del inicio del bloque. El logit ordinal de Elo
y las frecuencias del modelo ingenuo se ajustan solo con temporadas anteriores.

Puntos de comparación:
    naive      frecuencias históricas de 1/X/2 en la liga
    elo        solo Elo (logit ordinal sobre la diferencia de rating)
    dixon_coles el modelo publicado
    bookmaker  cuotas (de cierre cuando existen) sin margen
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import metrics
from .markets import implied_probs, outcome_probs
from .models.dixon_coles import DixonColes
from .models.elo import EloOutcomeModel

MODELS = ["dixon_coles", "elo", "naive", "bookmaker"]


def walk_forward(
    results: pd.DataFrame, elo_pre: pd.DataFrame, dc_cfg: dict, test_seasons: list[int]
) -> pd.DataFrame:
    df = results.join(elo_pre)
    df["y"] = metrics.outcome_code(df["hg"], df["ag"])
    first_season = int(df["season"].min())
    rows = []
    for season in test_seasons:
        train = df[df["season"] < season]
        test = df[df["season"] == season].sort_values("kickoff")
        if test.empty or train["season"].nunique() < 2:
            continue
        burned = train[train["season"] > first_season]  # el primer año el Elo aún no converge
        elo_model = EloOutcomeModel.fit(burned["elo_home"], burned["elo_away"], burned["y"])
        naive = np.bincount(train["y"], minlength=3) / len(train)

        start = test["kickoff"].min().normalize()
        block = ((test["kickoff"] - start).dt.days // 7).to_numpy()
        for b in np.unique(block):
            chunk = test[block == b]
            ref = chunk["kickoff"].min().normalize()
            dc = DixonColes.fit(
                df, ref, xi=dc_cfg["xi"], window_days=dc_cfg["window_days"],
                ridge=dc_cfg["ridge"], max_goals=dc_cfg["max_goals"],
            )
            p_elo = elo_model.predict(chunk["elo_home"], chunk["elo_away"])
            for i, row in enumerate(chunk.itertuples()):
                p_dc = outcome_probs(dc.score_matrix(row.home, row.away))
                p_bk = implied_probs(row.odds_h, row.odds_d, row.odds_a)
                rows.append({
                    "match_id": row.match_id, "league": row.league, "season": season,
                    "kickoff": row.kickoff, "home": row.home, "away": row.away, "y": row.y,
                    **_cols("dixon_coles", p_dc), **_cols("elo", p_elo[i]),
                    **_cols("naive", naive),
                    **_cols("bookmaker", p_bk if p_bk is not None else [np.nan] * 3),
                })
    return pd.DataFrame(rows)


def _cols(model: str, p) -> dict[str, float]:
    return {f"{model}_h": float(p[0]), f"{model}_d": float(p[1]), f"{model}_a": float(p[2])}


def probs_of(bt: pd.DataFrame, model: str) -> np.ndarray:
    return bt[[f"{model}_h", f"{model}_d", f"{model}_a"]].to_numpy()


def performance(bt: pd.DataFrame) -> dict:
    """Métricas por modelo, sobre el subconjunto común con cuotas (comparación justa)."""
    if bt.empty:
        return {"overall": {}, "by_season": [], "calibration": {}, "n_matches": 0}
    common = bt.dropna(subset=["bookmaker_h"])
    base = common if len(common) >= 0.5 * len(bt) else bt
    models = MODELS if base is common else [m for m in MODELS if m != "bookmaker"]
    y = base["y"].to_numpy()
    overall = {m: metrics.summary(probs_of(base, m), y) for m in models}
    by_season = []
    for season, g in base.groupby("season"):
        by_season.append({
            "season": f"{season}/{(season + 1) % 100:02d}",
            **{m: metrics.summary(probs_of(g, m), g["y"].to_numpy()) for m in models},
        })
    calib = {
        m: metrics.calibration(probs_of(base, m), y)
        for m in ("dixon_coles", "bookmaker") if m in models
    }
    return {
        "n_matches": int(len(base)),
        "excluded_without_odds": int(len(bt) - len(base)),
        "overall": overall,
        "by_season": by_season,
        "calibration": calib,
    }


def live_performance(log: list[dict], results: pd.DataFrame) -> dict:
    """Evalúa las predicciones PUBLICADAS: la última emitida antes del inicio de cada partido."""
    if not log:
        return {"n": 0, "metrics": None, "recent": []}
    entries = pd.DataFrame(log)
    entries["predicted_at"] = pd.to_datetime(entries["predicted_at"], utc=True)
    entries["kickoff"] = pd.to_datetime(entries["kickoff"], utc=True)
    entries = entries[entries["predicted_at"] < entries["kickoff"]]
    last = entries.sort_values("predicted_at").groupby("match_id").tail(1)
    played = last.merge(results[["match_id", "hg", "ag"]], on="match_id", how="inner")
    if played.empty:
        return {"n": 0, "metrics": None, "recent": []}
    p = np.array([[r["home"], r["draw"], r["away"]] for r in played["probs"]])
    y = metrics.outcome_code(played["hg"], played["ag"])
    recent = []
    for row, yi, pi in sorted(
        zip(played.itertuples(), y, p, strict=True), key=lambda t: t[0].kickoff, reverse=True
    )[:30]:
        recent.append({
            "match_id": row.match_id, "kickoff": row.kickoff.isoformat(),
            "home": row.home, "away": row.away, "score": f"{row.hg}-{row.ag}",
            "probs": {"home": pi[0], "draw": pi[1], "away": pi[2]},
            "hit": bool(np.argmax(pi) == yi),
        })
    return {"n": int(len(played)), "metrics": metrics.summary(p, y), "recent": recent}
