"""Tickets simulados: combinaciones de jugadas para comprobar si la estadística funciona.

Sin cuotas ni dinero: un ticket es un experimento. Se arma ANTES de los partidos con una
estrategia fija, se congela en un registro encadenado con hashes (data/tickets/log.jsonl) y,
cuando hay resultados, se resuelve. Si la estadística funciona, los tickets deberían ganarse
con la frecuencia que el modelo anunciaba (el producto de las probabilidades de sus jugadas).

Reglas:
- Cada jugada de un ticket es de un partido distinto (si fueran del mismo partido no serían
  independientes y la probabilidad conjunta no sería el producto).
- Distintos tickets pueden usar los mismos partidos con jugadas diferentes.
- Una estrategia usa cada partido una sola vez: el ticket no cambia aunque el pronóstico
  del partido cambie después.

Las mismas estrategias se simulan semana a semana en el backtest, para tener historial
desde el primer día.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .picks import actual_values, resolve


@dataclass
class Strategy:
    id: str
    name: str
    description: str
    groups: list[str] | None = None  # None = cualquier tipo de jugada
    sort: str = "prob"  # "prob" (más probable) o "lift" (más por encima del promedio de la liga)
    skip: int = 0  # saltar las primeras N jugadas (p. ej. el ticket "alternativo")
    legs: int = 3
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_cfg(cls, cfg: dict, legs: int) -> Strategy:
        known = {k: cfg[k] for k in ("id", "name", "description", "groups", "sort", "skip") if k in cfg}
        return cls(legs=cfg.get("legs", legs), **known)


def load_strategies(cfg: dict) -> list[Strategy]:
    return [Strategy.from_cfg(s, cfg.get("legs", 3)) for s in cfg.get("strategies", [])]


def _score(c: dict, sort: str) -> float:
    if sort == "lift":
        return c["prob"] - (c["base"] if c.get("base") is not None else c["prob"])
    return c["prob"]


def build_ticket(
    candidates: list[dict], strategy: Strategy, used_matches: set[str] | None = None
) -> list[dict] | None:
    """Elige las jugadas de un ticket. `candidates`: dicts con match_id, group, prob, base...
    Devuelve None si no hay suficientes partidos distintos."""
    used = set(used_matches or ())
    pool = [c for c in candidates if c["match_id"] not in used
            and (strategy.groups is None or c["group"] in strategy.groups)]
    pool.sort(key=lambda c: (_score(c, strategy.sort), c["prob"]), reverse=True)
    legs: list[dict] = []
    seen: set[str] = set()
    skipped = 0
    for c in pool:
        if c["match_id"] in seen:
            continue
        seen.add(c["match_id"])
        if skipped < strategy.skip:
            skipped += 1
            continue
        legs.append(c)
        if len(legs) == strategy.legs:
            return legs
    return None


def ticket_id(strategy_id: str, legs: list[dict]) -> str:
    body = strategy_id + "|" + "|".join(sorted(f"{leg['match_id']}:{leg['key']}" for leg in legs))
    return hashlib.sha1(body.encode("utf-8")).hexdigest()[:12]


def make_ticket(strategy: Strategy, legs: list[dict], created_at: str) -> dict:
    keep = ("match_id", "league", "home", "away", "kickoff", "key", "group", "group_label", "kind",
            "stat", "side", "line", "direction", "label", "prob", "prob_pick", "prob_model", "base")
    return {
        "id": ticket_id(strategy.id, legs),
        "strategy": strategy.id,
        "created_at": created_at,
        "legs": [{k: leg.get(k) for k in keep} for leg in legs],
        "prob": round(float(np.prod([leg["prob"] for leg in legs])), 4),
    }


def new_tickets(
    candidates: list[dict], strategies: list[Strategy], existing: list[dict], created_at: str,
    now: pd.Timestamp, horizon_days: float, strategy_k: dict[str, float] | None = None,
) -> list[dict]:
    """Tickets nuevos para partidos que empiezan dentro de `horizon_days` y que la estrategia
    todavía no ha usado. Repetir la ejecución no crea duplicados. `strategy_k`: factor de
    corrección aprendido por estrategia en el backtest."""
    soon = [c for c in candidates
            if now < pd.Timestamp(c["kickoff"]) <= now + pd.Timedelta(days=horizon_days)]
    out = []
    for s in strategies:
        used = {leg["match_id"] for t in existing if t["strategy"] == s.id for leg in t["legs"]}
        k = (strategy_k or {}).get(s.id, 1.0)
        while True:
            legs = build_ticket(soon, s, used)
            if legs is None:
                break
            out.append({**make_ticket(s, adjust_legs(legs, k), created_at), "k": k})
            used |= {leg["match_id"] for leg in legs}
            if s.skip:  # el ticket "alternativo" se arma una sola vez por tanda
                break
    return out


# ------------------------------------------------------------------ resolución
def resolve_tickets(
    tickets: list[dict], results: pd.DataFrame, stats_cfg: dict, now: pd.Timestamp,
    void_after_days: float = 3,
) -> list[dict]:
    """Añade el estado de cada jugada y del ticket: won / lost / pending / void.
    Una jugada es "void" (anulada) si el partido no tiene resultado varios días después
    de su hora de inicio (aplazado) o si falta la estadística necesaria."""
    by_id = results.set_index("match_id") if not results.empty else None
    out = []
    for t in tickets:
        legs = []
        for leg in t["legs"]:
            status = "pending"
            score = None
            if by_id is not None and leg["match_id"] in by_id.index:
                row = by_id.loc[leg["match_id"]]
                act = actual_values(row, stats_cfg)
                hit = resolve(leg, act)
                status = "void" if hit is None else ("won" if hit else "lost")
                score = f"{int(row['hg'])}-{int(row['ag'])}"
            elif now > pd.Timestamp(leg["kickoff"]) + pd.Timedelta(days=void_after_days):
                status = "void"
            legs.append({**leg, "status": status, "score": score})
        states = [leg["status"] for leg in legs]
        if "lost" in states:
            status = "lost"
        elif "pending" in states:
            status = "pending"
        elif all(s == "won" for s in states):
            status = "won"
        else:
            status = "void"
        out.append({**t, "legs": legs, "status": status})
    return out


def summarize(resolved: list[dict], strategies: list[Strategy]) -> list[dict]:
    """Por estrategia: ganados, perdidos, pendientes y frecuencia esperada vs real."""
    out = []
    for s in strategies:
        ts = [t for t in resolved if t["strategy"] == s.id]
        done = [t for t in ts if t["status"] in ("won", "lost")]
        won = sum(t["status"] == "won" for t in done)
        legs = [leg for t in ts for leg in t["legs"] if leg["status"] in ("won", "lost")]
        out.append({
            "strategy": s.id, "name": s.name, "description": s.description,
            "tickets": len(ts), "won": won, "lost": len(done) - won,
            "pending": sum(t["status"] == "pending" for t in ts),
            "void": sum(t["status"] == "void" for t in ts),
            "win_rate": round(won / len(done), 4) if done else None,
            "expected": round(float(np.mean([t["prob"] for t in done])), 4) if done else None,
            "legs_hit_rate": (round(sum(leg["status"] == "won" for leg in legs) / len(legs), 4)
                              if legs else None),
        })
    return out


# ------------------------------------------------------------------ backtest
def backtest_tickets(picks: pd.DataFrame, strategies: list[Strategy]) -> dict:
    """Simula cada estrategia semana a semana con los candidatos del backtest walk-forward.

    La corrección de probabilidades (k) se estima solo con temporadas ANTERIORES a la que se
    simula, igual que ocurriría en producción.
    """
    if picks.empty:
        return {"strategies": [], "weeks": 0}
    picks = picks.copy()
    picks["base"] = pd.to_numeric(picks["base"], errors="coerce")
    picks["prob_raw"] = picks["prob"]
    seasons = sorted(picks["season"].unique())
    for s in seasons:
        prev = picks[picks["season"] < s].dropna(subset=["base"]).assign(prob=lambda d: d["prob_raw"])
        if len(prev) < 100:
            continue
        k_all = shrink_factor(prev)
        k_grp = {g: shrink_factor(d) for g, d in prev.groupby("group") if len(d) >= 300}
        mask = (picks["season"] == s) & picks["base"].notna()
        k = picks.loc[mask, "group"].map(k_grp).fillna(k_all)
        base = picks.loc[mask, "base"]
        picks.loc[mask, "prob"] = base + k * (picks.loc[mask, "prob_raw"] - base)
    # Segunda capa de aprendizaje: cada estrategia vuelve a elegir lo más extremo, así que
    # reintroduce el sesgo. Con las jugadas que ESA estrategia eligió en temporadas anteriores
    # se aprende su propio factor k_estrategia y se corrige la probabilidad anunciada.
    tickets: dict[str, list[dict]] = {s.id: [] for s in strategies}
    legs_hist: dict[str, list[dict]] = {s.id: [] for s in strategies}
    for season in seasons:
        k_strat = {}
        for s in strategies:
            prev = pd.DataFrame(legs_hist[s.id])
            k_strat[s.id] = shrink_factor(prev) if len(prev) >= 60 else 1.0
        season_legs: dict[str, list[dict]] = {s.id: [] for s in strategies}
        for week, g in picks[picks["season"] == season].groupby("week"):
            cands = g.to_dict("records")
            for s in strategies:
                used: set[str] = set()
                while True:  # igual que en producción: varios tickets por jornada si hay partidos
                    legs = build_ticket(cands, s, used)
                    if legs is None:
                        break
                    used |= {leg["match_id"] for leg in legs}
                    probs = [_adjust(leg["prob"], leg["base"], k_strat[s.id]) for leg in legs]
                    tickets[s.id].append({
                        "season": season, "week": week, "won": all(leg["hit"] for leg in legs),
                        "prob": float(np.prod(probs)), "hits": [bool(leg["hit"]) for leg in legs],
                        "legs": [{"label": leg.get("label"), "match": leg.get("match"),
                                  "prob": round(p, 4), "hit": bool(leg["hit"])}
                                 for leg, p in zip(legs, probs, strict=True)],
                    })
                    season_legs[s.id] += [{"prob": leg["prob"], "base": leg["base"], "hit": leg["hit"]}
                                          for leg in legs if leg["base"] == leg["base"]]  # sin NaN
                    if s.skip:
                        break
        for s in strategies:
            legs_hist[s.id] += season_legs[s.id]

    out = []
    first = seasons[0] if len(seasons) > 1 else None  # sin pasado con qué corregir: no cuenta
    for s in strategies:
        r = [t for t in tickets[s.id] if t["season"] != first]
        if not r:
            continue
        won = np.array([t["won"] for t in r])
        prob = np.array([t["prob"] for t in r])
        legs_hit = np.array([h for t in r for h in t["hits"]])
        hist = pd.DataFrame(legs_hist[s.id])
        out.append({
            "strategy": s.id, "name": s.name, "tickets": int(len(r)), "won": int(won.sum()),
            "win_rate": round(float(won.mean()), 4), "expected": round(float(prob.mean()), 4),
            "legs_hit_rate": round(float(legs_hit.mean()), 4),
            "streak_max_lost": _max_streak(~won), "streak_max_won": _max_streak(won),
            # factor que se aplicará a los tickets FUTUROS de esta estrategia
            "k": round(shrink_factor(hist), 3) if len(hist) >= 60 else 1.0,
            "examples": [{k: v for k, v in t.items() if k != "hits"} for t in r[-8:][::-1]],
        })
    return {"strategies": out, "weeks": int(picks[picks["season"] != first]["week"].nunique())}


def _adjust(prob: float, base: float | None, k: float) -> float:
    if base is None or base != base:  # None o NaN
        return float(prob)
    return float(base + k * (prob - base))


def adjust_legs(legs: list[dict], k: float) -> list[dict]:
    """Aplica el factor aprendido de la estrategia a las jugadas de un ticket nuevo."""
    return [{**leg, "prob_pick": leg["prob"], "prob": round(_adjust(leg["prob"], leg.get("base"), k), 4)}
            for leg in legs]


def _max_streak(flags: np.ndarray) -> int:
    best = cur = 0
    for f in flags:
        cur = cur + 1 if f else 0
        best = max(best, cur)
    return int(best)


def shrink_factor(df: pd.DataFrame) -> float:
    """k de p_ajustada = base + k·(p − base), por mínimos cuadrados, acotado a [0.3, 1]."""
    d = df["prob"].to_numpy(dtype=float) - df["base"].to_numpy(dtype=float)
    r = df["hit"].to_numpy(dtype=float) - df["base"].to_numpy(dtype=float)
    den = float(np.sum(d * d))
    return float(np.clip(np.sum(d * r) / den, 0.3, 1.0)) if den > 0 else 1.0


def stable_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
