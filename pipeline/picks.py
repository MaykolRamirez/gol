"""Destacados: los sucesos más probables de todos los partidos analizados.

Para cada partido se generan "sucesos" candidatos (gana el local, más de 1.5 goles, más de
8.5 córners, ambos marcan...) con su probabilidad. Después:

1. se descartan los que están fuera de la banda [min_prob, max_prob]: por debajo no son
   "probables" y por encima son casi seguros y no aportan información;
2. se descartan los que no superan en `min_lift` a su frecuencia en la liga ("base"):
   "más de 4.5 tiros a puerta" ocurre en casi todos los partidos, así que un 88 % no dice
   nada del partido concreto. Solo interesa lo que el modelo ve por encima del promedio;
3. por partido se elige el mejor suceso de cada grupo (resultado, goles, córners...) y se
   quedan como máximo `per_match`, para que el top no lo acapare un solo partido;
4. el top global se ordena por probabilidad.

Solo se usan líneas estándar del mercado (configurables en leagues.yaml).

La misma regla se aplica en el backtest walk-forward, así que el historial de aciertos que
publica la web es el de exactamente este procedimiento.

Importante: alta probabilidad NO significa buena apuesta. Lo que importa para apostar es si la
probabilidad supera a la implícita en la cuota, y el mercado suele estar mejor informado.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .markets import outcome_probs, over_prob

BANDS = [(0.60, 0.70), (0.70, 0.80), (0.80, 0.90), (0.90, 1.00)]


@dataclass
class Event:
    group: str  # resultado, goles, corners, yellow_cards...
    kind: str  # 1x2, dc, total, team_total, btts, most
    stat: str  # goals o la clave de la estadística
    side: str | None  # home, draw, away, 1X, X2, 12, yes, no
    line: float | None
    direction: str | None  # over / under
    prob: float
    market: float | None = None
    base: float | None = None  # frecuencia del suceso en la liga (temporadas recientes)

    @property
    def key(self) -> str:
        parts = [self.kind, self.stat, self.side or "", "" if self.line is None else str(self.line),
                 self.direction or ""]
        return ":".join(parts)

    def label(self, home: str, away: str, units: dict[str, str]) -> str:
        team = {"home": home, "away": away}.get(self.side or "", "")
        unit = units.get(self.stat, self.stat)
        if self.kind == "1x2":
            return "Empate" if self.side == "draw" else f"Gana {team}"
        if self.kind == "dc":
            return {"1X": f"{home} o empate", "X2": f"{away} o empate", "12": "No hay empate"}[self.side]
        if self.kind == "btts":
            return "Ambos equipos marcan" if self.side == "yes" else "No marcan los dos"
        if self.kind == "total":
            if self.stat == "first_half_goals" and self.line == 0.5:
                return "Hay gol en el 1.er tiempo" if self.direction == "over" else "0-0 al descanso"
            return f"{'Más' if self.direction == 'over' else 'Menos'} de {self.line} {unit}"
        if self.kind == "team_total":
            if self.stat == "goals" and self.line == 0.5:
                return f"{team} marca" if self.direction == "over" else f"{team} no marca"
            return f"{team}: {'más' if self.direction == 'over' else 'menos'} de {self.line} {unit}"
        if self.kind == "most":
            return f"{team} tendrá más {unit}"
        return self.key

    def as_dict(self, home: str, away: str, units: dict[str, str]) -> dict:
        d = asdict(self)
        d["prob"] = round(float(self.prob), 4)
        d["market"] = None if self.market is None else round(float(self.market), 4)
        d["base"] = None if self.base is None else round(float(self.base), 4)
        d["key"] = self.key
        d["label"] = self.label(home, away, units)
        return d


# ------------------------------------------------------------------ generación
def goal_events(matrix: np.ndarray, market_1x2=None, market_over25: float | None = None) -> list[Event]:
    p = outcome_probs(matrix)
    mk = market_1x2 if market_1x2 is not None else [None, None, None]
    msum = (lambda i, j: None if mk[i] is None else float(mk[i] + mk[j]))  # noqa: E731
    ev = [
        Event("resultado", "1x2", "goals", "home", None, None, p[0], mk[0]),
        Event("resultado", "1x2", "goals", "draw", None, None, p[1], mk[1]),
        Event("resultado", "1x2", "goals", "away", None, None, p[2], mk[2]),
        Event("resultado", "dc", "goals", "1X", None, None, p[0] + p[1], msum(0, 1)),
        Event("resultado", "dc", "goals", "X2", None, None, p[1] + p[2], msum(1, 2)),
        Event("resultado", "dc", "goals", "12", None, None, p[0] + p[2], msum(0, 2)),
    ]
    for line in (1.5, 2.5, 3.5):
        over = over_prob(matrix, line)
        m_over = market_over25 if line == 2.5 else None
        ev.append(Event("goles", "total", "goals", None, line, "over", over, m_over))
        ev.append(Event("goles", "total", "goals", None, line, "under", 1 - over,
                        None if m_over is None else 1 - m_over))
    home_g, away_g = matrix.sum(axis=1), matrix.sum(axis=0)
    for side, dist in (("home", home_g), ("away", away_g)):
        ev.append(Event("goles", "team_total", "goals", side, 0.5, "over", 1 - dist[0]))
        ev.append(Event("goles", "team_total", "goals", side, 0.5, "under", dist[0]))
        ev.append(Event("goles", "team_total", "goals", side, 1.5, "over", dist[2:].sum()))
    btts = float(matrix[1:, 1:].sum())
    ev.append(Event("goles", "btts", "goals", "yes", None, None, btts))
    ev.append(Event("goles", "btts", "goals", "no", None, None, 1 - btts))
    return ev


def stat_events(
    key: str, ph: np.ndarray, pa: np.ndarray, total: np.ndarray, lines: list[float]
) -> list[Event]:
    ev = []
    for line in lines:
        over = float(total[int(line + 0.5):].sum())
        ev.append(Event(key, "total", key, None, line, "over", over))
        ev.append(Event(key, "total", key, None, line, "under", 1 - over))
    if key != "first_half_goals":
        joint = np.outer(ph, pa)
        i, j = np.indices(joint.shape)
        ev.append(Event(key, "most", key, "home", None, None, float(joint[i > j].sum())))
        ev.append(Event(key, "most", key, "away", None, None, float(joint[i < j].sum())))
    return ev


# ------------------------------------------------------------------ selección
def select_match_picks(
    events: list[Event], min_prob: float, max_prob: float, per_match: int,
    exclude: set[str] | None = None, min_lift: float = 0.0,
) -> list[Event]:
    exclude = exclude or set()
    best: dict[str, Event] = {}
    for e in events:
        if e.group in exclude or not (min_prob <= e.prob <= max_prob):
            continue
        if e.base is not None and e.prob - e.base < min_lift:
            continue
        if e.group not in best or e.prob > best[e.group].prob:
            best[e.group] = e
    return sorted(best.values(), key=lambda e: e.prob, reverse=True)[:per_match]


# ------------------------------------------------------------------ resolución
def resolve(event: dict | Event, actual: dict[str, tuple[float, float]]) -> bool | None:
    """¿Ocurrió el suceso? `actual` = {"goals": (local, visita), "corners": (...), ...}.
    Devuelve None si falta el dato."""
    e = event if isinstance(event, dict) else asdict(event)
    vals = actual.get(e["stat"])
    if vals is None or any(v is None or np.isnan(v) for v in vals):
        return None
    h, a = vals
    kind, side, line, direction = e["kind"], e["side"], e["line"], e["direction"]
    if kind == "1x2":
        return {"home": h > a, "draw": h == a, "away": h < a}[side]
    if kind == "dc":
        return {"1X": h >= a, "X2": h <= a, "12": h != a}[side]
    if kind == "btts":
        return (h >= 1 and a >= 1) == (side == "yes")
    if kind == "total":
        return (h + a > line) == (direction == "over")
    if kind == "team_total":
        v = h if side == "home" else a
        return (v > line) == (direction == "over")
    if kind == "most":
        return h > a if side == "home" else a > h
    return None


class BaseRates:
    """Frecuencia de cada suceso en un conjunto de partidos (p. ej. las últimas 3 temporadas).

    Es la referencia "ingenua": lo que acertaría alguien que no mira a los equipos.
    """

    def __init__(self, matches, stats_cfg: dict):
        self._data: dict[str, tuple[np.ndarray, np.ndarray]] = {
            "goals": (matches["hg"].to_numpy(dtype=float), matches["ag"].to_numpy(dtype=float))
        }
        for key, cfg in stats_cfg.items():
            if cfg["home"] in matches and cfg["away"] in matches:
                h = matches[cfg["home"]].to_numpy(dtype=float)
                a = matches[cfg["away"]].to_numpy(dtype=float)
                ok = ~(np.isnan(h) | np.isnan(a))
                if ok.sum() >= 50:
                    self._data[key] = (h[ok], a[ok])
        self._cache: dict[str, float | None] = {}

    def rate(self, e: Event) -> float | None:
        if e.key not in self._cache:
            self._cache[e.key] = self._compute(e)
        return self._cache[e.key]

    def _compute(self, e: Event) -> float | None:
        if e.stat not in self._data:
            return None
        h, a = self._data[e.stat]
        if e.kind == "1x2":
            hit = {"home": h > a, "draw": h == a, "away": h < a}[e.side]
        elif e.kind == "dc":
            hit = {"1X": h >= a, "X2": h <= a, "12": h != a}[e.side]
        elif e.kind == "btts":
            hit = ((h >= 1) & (a >= 1)) == (e.side == "yes")
        elif e.kind == "total":
            hit = (h + a > e.line) == (e.direction == "over")
        elif e.kind == "team_total":
            hit = ((h if e.side == "home" else a) > e.line) == (e.direction == "over")
        elif e.kind == "most":
            hit = h > a if e.side == "home" else a > h
        else:
            return None
        return float(np.mean(hit))

    def annotate(self, events: list[Event]) -> list[Event]:
        for e in events:
            e.base = self.rate(e)
        return events


def actual_values(row, stats_cfg: dict) -> dict[str, tuple[float, float]]:
    """Valores reales de un partido (fila de resultados) para resolver sucesos."""
    get = (lambda c: float(getattr(row, c)) if hasattr(row, c) else float(row[c]))  # noqa: E731
    out = {"goals": (get("hg"), get("ag"))}
    for key, cfg in stats_cfg.items():
        try:
            out[key] = (get(cfg["home"]), get(cfg["away"]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def band_of(p: float) -> str:
    for lo, hi in BANDS:
        if lo <= p < hi or (hi == 1.0 and p == 1.0):
            return f"{int(lo * 100)}-{int(hi * 100)}"
    return "<60"


# ------------------------------------------------------------------ corrección del sesgo de selección
# Al quedarse con los sucesos más probables se eligen justo aquellos en que el modelo más se
# pasó ("maldición del ganador"). La probabilidad publicada se acerca a la frecuencia de la liga:
#     p_publicada = base + k · (p_modelo − base),   0.3 ≤ k ≤ 1
# Producción y backtest usan ESTAS funciones, para que el historial que muestra la web sea el
# del mismo procedimiento que se publica.
SHRINK_MIN_ALL = 100  # sucesos con base necesarios para estimar el k global
SHRINK_MIN_GROUP = 300  # ... y para darle a un tipo de jugada su propio k


def shrink_factor(df: pd.DataFrame) -> float:
    """k de p_ajustada = base + k·(p − base), por mínimos cuadrados, acotado a [0.3, 1]."""
    d = df["prob"].to_numpy(dtype=float) - df["base"].to_numpy(dtype=float)
    r = df["hit"].to_numpy(dtype=float) - df["base"].to_numpy(dtype=float)
    den = float(np.sum(d * d))
    return float(np.clip(np.sum(d * r) / den, 0.3, 1.0)) if den > 0 else 1.0


def learn_shrink(history: pd.DataFrame) -> dict | None:
    """Aprende k (global y por tipo de jugada) de un historial con columnas prob, base, hit, group.
    None si no hay datos suficientes (entonces no se corrige: k = 1)."""
    if history.empty or "base" not in history:
        return None
    sel = history.dropna(subset=["base"])
    if len(sel) < SHRINK_MIN_ALL:
        return None
    return {
        "k": round(shrink_factor(sel), 3), "n": int(len(sel)),
        "by_group": {
            grp: {"k": round(shrink_factor(g), 3), "n": int(len(g)),
                  "hit_rate": round(float(g["hit"].mean()), 4),
                  "avg_prob": round(float(g["prob"].mean()), 4)}
            for grp, g in sel.groupby("group") if len(g) >= SHRINK_MIN_GROUP
        },
    }


def shrink_k(shrink: dict | None, group: str) -> float:
    """k que corresponde a un tipo de jugada: el suyo si lo tiene, si no el global, si no 1."""
    if not shrink:
        return 1.0
    return (shrink.get("by_group", {}).get(group) or shrink).get("k", 1.0)


def apply_shrink(prob, base, k):
    """p_publicada = base + k·(p − base). Si no hay base (None/NaN) devuelve prob sin cambios.
    Acepta escalares (devuelve float) o arreglos/Series (devuelve ndarray)."""
    p = np.asarray(prob, dtype=float)
    b = np.asarray(np.nan if base is None else base, dtype=float)
    out = np.where(np.isnan(b), p, b + np.asarray(k, dtype=float) * (p - b))
    return float(out) if out.ndim == 0 else out
