"""Modelo Dixon-Coles (1997) con decaimiento temporal y regularización.

    goles_local  ~ Poisson(λ),  log λ = home + ataque[local]  + defensa[visita]
    goles_visita ~ Poisson(μ),  log μ =        ataque[visita] + defensa[local]

más la corrección τ(x, y, λ, μ, ρ) para los marcadores 0-0, 1-0, 0-1 y 1-1.
Cada partido pesa exp(-ξ · días_transcurridos), así lo reciente pesa más.

La función objetivo incluye:
- una penalización (Σ ataque)² que fija la escala (el modelo no es identificable sin ella);
- una penalización L2 (`ridge`) que encoge hacia la media a los equipos con pocos partidos.
El gradiente es analítico, por lo que un ajuste tarda milisegundos y el backtest
walk-forward puede reajustar el modelo cada semana.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import poisson

RHO_BOUNDS = (-0.2, 0.2)


@dataclass
class DixonColes:
    teams: list[str]
    attack: np.ndarray
    defence: np.ndarray
    home: float
    rho: float
    max_goals: int = 10

    # ---------------------------------------------------------------- predicción
    def _params(self, team: str) -> tuple[float, float]:
        idx = self._index.get(team)
        if idx is not None:
            return float(self.attack[idx]), float(self.defence[idx])
        # Equipo sin historial (p. ej. ascendido): se asume el nivel medio de los 3 más débiles.
        strength = self.attack - self.defence
        weakest = np.argsort(strength)[:3]
        return float(self.attack[weakest].mean()), float(self.defence[weakest].mean())

    def expected_goals(self, home: str, away: str) -> tuple[float, float]:
        ah, dh = self._params(home)
        aa, da = self._params(away)
        return float(np.exp(self.home + ah + da)), float(np.exp(aa + dh))

    def score_matrix(self, home: str, away: str) -> np.ndarray:
        """Matriz P[goles_local, goles_visita], normalizada para sumar 1."""
        lam, mu = self.expected_goals(home, away)
        g = np.arange(self.max_goals + 1)
        m = np.outer(poisson.pmf(g, lam), poisson.pmf(g, mu))
        m[0, 0] *= 1 - lam * mu * self.rho
        m[0, 1] *= 1 + lam * self.rho
        m[1, 0] *= 1 + mu * self.rho
        m[1, 1] *= 1 - self.rho
        m = np.clip(m, 0, None)
        return m / m.sum()

    def is_known(self, team: str) -> bool:
        return team in self._index

    def __post_init__(self) -> None:
        self._index = {t: i for i, t in enumerate(self.teams)}

    # ---------------------------------------------------------------- ajuste
    @classmethod
    def fit(
        cls,
        matches: pd.DataFrame,
        ref_date: pd.Timestamp,
        xi: float = 0.0019,
        window_days: int = 1100,
        ridge: float = 0.5,
        max_goals: int = 10,
    ) -> DixonColes:
        """Ajusta con los partidos ANTERIORES a `ref_date` (nunca usa información futura)."""
        m = matches[(matches["kickoff"] < ref_date)]
        age = (ref_date - m["kickoff"]).dt.total_seconds().to_numpy() / 86400.0
        m = m[age <= window_days]
        age = age[age <= window_days]
        if len(m) < 50:
            raise ValueError(f"Muy pocos partidos para ajustar Dixon-Coles ({len(m)})")

        teams = sorted(set(m["home"]) | set(m["away"]))
        idx = {t: i for i, t in enumerate(teams)}
        h = m["home"].map(idx).to_numpy()
        a = m["away"].map(idx).to_numpy()
        x = m["hg"].to_numpy(dtype=float)
        y = m["ag"].to_numpy(dtype=float)
        w = np.exp(-xi * age)
        n = len(teams)

        def unpack(theta: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, float]:
            return theta[:n], theta[n : 2 * n], theta[2 * n], theta[2 * n + 1]

        def objective(theta: np.ndarray) -> tuple[float, np.ndarray]:
            att, dfn, home, rho = unpack(theta)
            log_lam = home + att[h] + dfn[a]
            log_mu = att[a] + dfn[h]
            lam, mu = np.exp(log_lam), np.exp(log_mu)

            tau = np.ones_like(lam)
            dtau_lam = np.zeros_like(lam)
            dtau_mu = np.zeros_like(lam)
            dtau_rho = np.zeros_like(lam)
            s00 = (x == 0) & (y == 0)
            s01 = (x == 0) & (y == 1)
            s10 = (x == 1) & (y == 0)
            s11 = (x == 1) & (y == 1)
            tau[s00] = 1 - lam[s00] * mu[s00] * rho
            dtau_lam[s00] = -mu[s00] * rho
            dtau_mu[s00] = -lam[s00] * rho
            dtau_rho[s00] = -lam[s00] * mu[s00]
            tau[s01] = 1 + lam[s01] * rho
            dtau_lam[s01] = rho
            dtau_rho[s01] = lam[s01]
            tau[s10] = 1 + mu[s10] * rho
            dtau_mu[s10] = rho
            dtau_rho[s10] = mu[s10]
            tau[s11] = 1 - rho
            dtau_rho[s11] = -1.0
            tau = np.maximum(tau, 1e-10)

            ll = w * (np.log(tau) + x * log_lam - lam + y * log_mu - mu)
            # derivadas respecto a log λ y log μ
            g_lam = w * (lam * dtau_lam / tau + x - lam)
            g_mu = w * (mu * dtau_mu / tau + y - mu)
            g_rho = float(np.sum(w * dtau_rho / tau))

            g_att = np.bincount(h, g_lam, n) + np.bincount(a, g_mu, n)
            g_def = np.bincount(a, g_lam, n) + np.bincount(h, g_mu, n)
            g_home = float(np.sum(g_lam))

            s = att.sum()
            loss = -ll.sum() + s**2 + ridge * (np.sum(att**2) + np.sum(dfn**2))
            grad_att = -g_att + 2 * s + 2 * ridge * att
            grad_def = -g_def + 2 * ridge * dfn
            grad = np.concatenate([grad_att, grad_def, [-g_home, -g_rho]])
            return float(loss), grad

        theta0 = np.concatenate([np.zeros(n), np.zeros(n), [0.25, 0.0]])
        bounds = [(None, None)] * (2 * n + 1) + [RHO_BOUNDS]
        res = minimize(objective, theta0, jac=True, method="L-BFGS-B", bounds=bounds)
        att, dfn, home, rho = unpack(res.x)
        # Ajuste fino de la escala: ataque medio = 0 (no cambia λ ni μ).
        shift = att.mean()
        att = att - shift
        dfn = dfn + shift
        return cls(teams, att, dfn, float(home), float(rho), max_goals=max_goals)
