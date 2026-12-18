"""Modelo de conteo por equipo para estadísticas del partido (córners, tarjetas, tiros...).

Misma idea que Dixon-Coles, aplicada a cualquier estadística que se pueda contar:

    stat_local  ~ NB(media = exp(home + ataque[local]  + defensa[visita]))
    stat_visita ~ NB(media = exp(       ataque[visita] + defensa[local]))

- "ataque" es cuánto genera un equipo (p. ej. córners a favor) y "defensa" cuánto concede.
- Los partidos recientes pesan más (decaimiento exp(-ξ·días)) y hay regularización L2.
- Las medias se ajustan por cuasi-verosimilitud de Poisson (consistente aunque haya
  sobredispersión) y después se estima la sobredispersión con el método de momentos:
  Var = m + m²/r. Córners y tarjetas suelen estar sobredispersos: una binomial negativa
  da rangos más realistas que una Poisson.
- Local y visita se tratan como independientes. Es una simplificación: en la práctica
  el total depende algo del estado del partido.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import nbinom, poisson

POISSON_LIMIT = 1e4  # r por encima de esto ≈ Poisson


@dataclass
class TeamCountModel:
    stat: str
    teams: list[str]
    attack: np.ndarray
    defence: np.ndarray
    home: float
    intercept: float
    r: float
    n_matches: int
    _index: dict[str, int] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._index = {t: i for i, t in enumerate(self.teams)}

    def is_known(self, team: str) -> bool:
        return team in self._index

    def _params(self, team: str) -> tuple[float, float]:
        i = self._index.get(team)
        # Equipo sin historial: se asume un equipo medio (0, 0).
        return (float(self.attack[i]), float(self.defence[i])) if i is not None else (0.0, 0.0)

    def expected(self, home: str, away: str) -> tuple[float, float]:
        ah, dh = self._params(home)
        aa, da = self._params(away)
        return (
            float(np.exp(self.intercept + self.home + ah + da)),
            float(np.exp(self.intercept + aa + dh)),
        )

    def pmf(self, mean: float, kmax: int) -> np.ndarray:
        k = np.arange(kmax + 1)
        if self.r >= POISSON_LIMIT:
            p = poisson.pmf(k, mean)
        else:
            p = nbinom.pmf(k, self.r, self.r / (self.r + mean))
        return p / p.sum()

    def distributions(self, home: str, away: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(pmf local, pmf visita, pmf total) truncadas donde la cola ya es despreciable."""
        mh, ma = self.expected(home, away)
        kmax = int(max(mh, ma) * 4 + 15)
        ph, pa = self.pmf(mh, kmax), self.pmf(ma, kmax)
        return ph, pa, np.convolve(ph, pa)

    @classmethod
    def fit(
        cls,
        stat: str,
        matches: pd.DataFrame,
        col_home: str,
        col_away: str,
        ref_date: pd.Timestamp,
        xi: float = 0.0019,
        window_days: int = 1100,
        ridge: float = 1.0,
        min_matches: int = 150,
    ) -> TeamCountModel | None:
        """Ajusta con partidos anteriores a `ref_date`. None si no hay datos suficientes."""
        m = matches[(matches["kickoff"] < ref_date)].dropna(subset=[col_home, col_away])
        age = (ref_date - m["kickoff"]).dt.total_seconds().to_numpy() / 86400.0
        keep = age <= window_days
        m, age = m[keep], age[keep]
        if len(m) < min_matches:
            return None
        teams = sorted(set(m["home"]) | set(m["away"]))
        idx = {t: i for i, t in enumerate(teams)}
        h = m["home"].map(idx).to_numpy()
        a = m["away"].map(idx).to_numpy()
        x = m[col_home].to_numpy(dtype=float)
        y = m[col_away].to_numpy(dtype=float)
        w = np.exp(-xi * age)
        n = len(teams)
        base = float(np.log(max((np.average(x, weights=w) + np.average(y, weights=w)) / 2, 1e-3)))

        def objective(theta: np.ndarray) -> tuple[float, np.ndarray]:
            att, dfn, home, c = theta[:n], theta[n : 2 * n], theta[2 * n], theta[2 * n + 1]
            log_lam = c + home + att[h] + dfn[a]
            log_mu = c + att[a] + dfn[h]
            lam, mu = np.exp(log_lam), np.exp(log_mu)
            ll = w * (x * log_lam - lam + y * log_mu - mu)
            g_lam = w * (x - lam)
            g_mu = w * (y - mu)
            s_att, s_def = att.sum(), dfn.sum()
            loss = -ll.sum() + s_att**2 + s_def**2 + ridge * (np.sum(att**2) + np.sum(dfn**2))
            grad_att = -(np.bincount(h, g_lam, n) + np.bincount(a, g_mu, n)) + 2 * s_att + 2 * ridge * att
            grad_def = -(np.bincount(a, g_lam, n) + np.bincount(h, g_mu, n)) + 2 * s_def + 2 * ridge * dfn
            grad = np.concatenate([grad_att, grad_def, [-g_lam.sum(), -(g_lam.sum() + g_mu.sum())]])
            return float(loss), grad

        theta0 = np.concatenate([np.zeros(2 * n), [0.0, base]])
        res = minimize(objective, theta0, jac=True, method="L-BFGS-B")
        att, dfn, home, c = res.x[:n], res.x[n : 2 * n], float(res.x[2 * n]), float(res.x[2 * n + 1])

        # Sobredispersión por momentos: E[(y-m)² - m] = m²/r
        lam = np.exp(c + home + att[h] + dfn[a])
        mu = np.exp(c + att[a] + dfn[h])
        resid = np.concatenate([(x - lam) ** 2 - lam, (y - mu) ** 2 - mu])
        msq = np.concatenate([lam**2, mu**2])
        ww = np.concatenate([w, w])
        inv_r = float(np.sum(ww * resid) / np.sum(ww * msq))
        r = 1.0 / inv_r if inv_r > 1.0 / POISSON_LIMIT else POISSON_LIMIT
        return cls(stat, teams, att, dfn, home, c, float(r), int(len(m)))
