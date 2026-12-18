"""Métricas de probabilidad para 1X2. Resultado codificado: 0 = local, 1 = empate, 2 = visita."""

from __future__ import annotations

import numpy as np

EPS = 1e-15


def outcome_code(hg: np.ndarray, ag: np.ndarray) -> np.ndarray:
    hg, ag = np.asarray(hg), np.asarray(ag)
    return np.where(hg > ag, 0, np.where(hg == ag, 1, 2))


def _onehot(y: np.ndarray) -> np.ndarray:
    o = np.zeros((len(y), 3))
    o[np.arange(len(y)), y] = 1.0
    return o


def log_loss(p: np.ndarray, y: np.ndarray) -> float:
    return float(-np.mean(np.log(np.clip(p[np.arange(len(y)), y], EPS, 1.0))))


def brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean(np.sum((p - _onehot(y)) ** 2, axis=1)))


def rps(p: np.ndarray, y: np.ndarray) -> float:
    """Ranked Probability Score: respeta el orden local < empate < visita."""
    cp = np.cumsum(p, axis=1)[:, :2]
    co = np.cumsum(_onehot(y), axis=1)[:, :2]
    return float(np.mean(np.sum((cp - co) ** 2, axis=1) / 2.0))


def accuracy(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean(np.argmax(p, axis=1) == y))


def summary(p: np.ndarray, y: np.ndarray) -> dict[str, float]:
    return {
        "n": int(len(y)),
        "log_loss": round(log_loss(p, y), 4),
        "brier": round(brier(p, y), 4),
        "rps": round(rps(p, y), 4),
        "accuracy": round(accuracy(p, y), 4),
    }


def binary_summary(p: np.ndarray, hit: np.ndarray) -> dict[str, float]:
    """Métricas de un mercado de sí/no (p. ej. más de 9.5 córners)."""
    p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    hit = np.asarray(hit, dtype=float)
    return {
        "n": int(len(p)),
        "log_loss": round(float(-np.mean(hit * np.log(p) + (1 - hit) * np.log(1 - p))), 4),
        "brier": round(float(np.mean((p - hit) ** 2)), 4),
    }


def binary_calibration(p: np.ndarray, hit: np.ndarray, bins: int = 10) -> list[dict[str, float]]:
    return _calibration_bins(np.asarray(p, dtype=float), np.asarray(hit, dtype=float), bins)


def calibration(p: np.ndarray, y: np.ndarray, bins: int = 10) -> list[dict[str, float]]:
    """Diagrama de fiabilidad agrupando las 3 clases (uno contra el resto)."""
    return _calibration_bins(p.ravel(), _onehot(y).ravel(), bins)


def _calibration_bins(probs: np.ndarray, hits: np.ndarray, bins: int) -> list[dict[str, float]]:
    edges = np.linspace(0, 1, bins + 1)
    which = np.clip(np.digitize(probs, edges) - 1, 0, bins - 1)
    out = []
    for b in range(bins):
        mask = which == b
        if mask.sum() == 0:
            continue
        out.append(
            {
                "bin": round(float((edges[b] + edges[b + 1]) / 2), 3),
                "predicted": round(float(probs[mask].mean()), 4),
                "observed": round(float(hits[mask].mean()), 4),
                "count": int(mask.sum()),
            }
        )
    return out
