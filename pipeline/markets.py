"""Mercados derivados de una matriz de marcadores y de las cuotas."""

from __future__ import annotations

import numpy as np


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


def implied_probs(odds_h: float, odds_d: float, odds_a: float) -> np.ndarray | None:
    """Probabilidades implícitas sin margen (normalización proporcional)."""
    odds = np.array([odds_h, odds_d, odds_a], dtype=float)
    if np.any(~np.isfinite(odds)) or np.any(odds <= 1.0):
        return None
    inv = 1.0 / odds
    return inv / inv.sum()
