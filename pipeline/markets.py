"""Mercados derivados de una matriz de marcadores, de distribuciones de conteo y de las cuotas."""

from __future__ import annotations

import numpy as np


# ------------------------------------------------------------------ goles (matriz de marcadores)
def outcome_probs(matrix: np.ndarray) -> np.ndarray:
    """[P(local), P(empate), P(visita)]."""
    return np.array([np.tril(matrix, -1).sum(), np.trace(matrix), np.triu(matrix, 1).sum()])


def over_prob(matrix: np.ndarray, line: float = 2.5) -> float:
    g = np.arange(matrix.shape[0])
    total = g[:, None] + g[None, :]
    return float(matrix[total > line].sum())


def btts_prob(matrix: np.ndarray) -> float:
    return float(matrix[1:, 1:].sum())


def top_scores(matrix: np.ndarray, k: int = 5) -> list[tuple[str, float]]:
    flat = np.argsort(matrix, axis=None)[::-1][:k]
    out = []
    for f in flat:
        i, j = np.unravel_index(f, matrix.shape)
        out.append((f"{i}-{j}", round(float(matrix[i, j]), 4)))
    return out


def total_distribution(matrix: np.ndarray) -> np.ndarray:
    """P(total de goles = k)."""
    n = matrix.shape[0]
    out = np.zeros(2 * n - 1)
    for i in range(n):
        out[i : i + n] += matrix[i]
    return out


def goal_markets(matrix: np.ndarray) -> dict:
    """Todos los mercados de goles que se derivan de la matriz de marcadores."""
    r = lambda v: round(float(v), 4)  # noqa: E731
    p_home, p_draw, p_away = outcome_probs(matrix)
    home_goals = matrix.sum(axis=1)
    away_goals = matrix.sum(axis=0)
    total = total_distribution(matrix)
    return {
        "total_goals": {
            "distribution": [[str(k) if k < 6 else "6+", r(total[k] if k < 6 else total[6:].sum())]
                             for k in range(7)],
            "lines": [{"line": ln, "over": r(over_prob(matrix, ln))} for ln in (0.5, 1.5, 2.5, 3.5, 4.5)],
        },
        "team_goals": {
            side: [{"line": ln, "over": r(dist[int(ln + 0.5):].sum())} for ln in (0.5, 1.5, 2.5)]
            for side, dist in (("home", home_goals), ("away", away_goals))
        },
        "double_chance": {"1X": r(p_home + p_draw), "X2": r(p_draw + p_away), "12": r(p_home + p_away)},
        "draw_no_bet": {"home": r(p_home / (1 - p_draw)), "away": r(p_away / (1 - p_draw))},
        "clean_sheet": {"home": r(away_goals[0]), "away": r(home_goals[0])},
        "win_to_nil": {"home": r(matrix[1:, 0].sum()), "away": r(matrix[0, 1:].sum())},
        "margin": {
            "home_by_2plus": r(_tail(matrix, 2, home=True)),
            "away_by_2plus": r(_tail(matrix, 2, home=False)),
        },
        "btts": r(btts_prob(matrix)),
        "btts_and_over_2_5": r(_btts_over(matrix, 2.5)),
    }


def _tail(matrix: np.ndarray, d_min: int, home: bool) -> float:
    """Probabilidad de ganar por d_min goles o más."""
    n = matrix.shape[0]
    i, j = np.indices((n, n))
    mask = (i - j >= d_min) if home else (j - i >= d_min)
    return float(matrix[mask].sum())


def _btts_over(matrix: np.ndarray, line: float) -> float:
    n = matrix.shape[0]
    i, j = np.indices((n, n))
    return float(matrix[(i >= 1) & (j >= 1) & (i + j > line)].sum())


def half_time_markets(ph: np.ndarray, pa: np.ndarray) -> dict:
    """Mercados del primer tiempo a partir de distribuciones independientes de goles al descanso."""
    m = np.outer(ph, pa)
    p = outcome_probs(m)
    return {
        "probs": {k: round(float(v), 4) for k, v in zip(("home", "draw", "away"), p, strict=True)},
        "goal_in_first_half": round(float(1 - m[0, 0]), 4),
        "over_1_5": round(over_prob(m, 1.5), 4),
    }


# ------------------------------------------------------------------ estadísticas (conteos)
def count_markets(ph: np.ndarray, pa: np.ndarray, total: np.ndarray, mh: float, ma: float) -> dict:
    """Esperados, rango del 80 %, más/menos en líneas alrededor del esperado y quién tendrá más."""
    r = lambda v: round(float(v), 4)  # noqa: E731
    exp_total = mh + ma
    cdf = np.cumsum(total)
    lo = int(np.searchsorted(cdf, 0.10))
    hi = int(np.searchsorted(cdf, 0.90))
    center = int(np.floor(exp_total))
    lines = [c + 0.5 for c in range(max(center - 2, 0), center + 3)]
    team_line = lambda dist, m: [  # noqa: E731
        {"line": ln, "over": r(dist[int(ln + 0.5):].sum())}
        for ln in [c + 0.5 for c in range(max(int(np.floor(m)) - 1, 0), int(np.floor(m)) + 2)]
    ]
    joint = np.outer(ph, pa)
    n = len(ph)
    i, j = np.indices((n, n))
    return {
        "expected": {"home": round(mh, 2), "away": round(ma, 2), "total": round(exp_total, 2)},
        "range80": [lo, hi],
        "lines": [{"line": ln, "over": r(total[int(ln + 0.5):].sum())} for ln in lines],
        "team_lines": {"home": team_line(ph, mh), "away": team_line(pa, ma)},
        "most": {
            "home": r(joint[i > j].sum()), "equal": r(joint[i == j].sum()), "away": r(joint[i < j].sum()),
        },
    }


def over_from_total(total: np.ndarray, line: float) -> float:
    return float(total[int(line + 0.5):].sum())


# ------------------------------------------------------------------ cuotas
def implied_probs(odds_h: float, odds_d: float, odds_a: float) -> np.ndarray | None:
    """Probabilidades implícitas sin margen (normalización proporcional)."""
    odds = np.array([odds_h, odds_d, odds_a], dtype=float)
    if np.any(~np.isfinite(odds)) or np.any(odds <= 1.0):
        return None
    inv = 1.0 / odds
    return inv / inv.sum()


def implied_two_way(odds_yes: float, odds_no: float) -> float | None:
    """Probabilidad implícita sin margen de un mercado de dos opciones (p. ej. más de 2.5)."""
    odds = np.array([odds_yes, odds_no], dtype=float)
    if np.any(~np.isfinite(odds)) or np.any(odds <= 1.0):
        return None
    inv = 1.0 / odds
    return float(inv[0] / inv.sum())
