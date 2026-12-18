"""Tickets simulados: combinaciones de jugadas para comprobar si la estadística funciona.

Sin cuotas ni dinero: un ticket es un experimento. Se arma ANTES de los partidos, se congela
en un registro encadenado con hashes (data/tickets/log.jsonl) y, cuando hay resultados, se
resuelve. Si la estadística funciona, los tickets deberían ganarse con la frecuencia que el
modelo anunciaba (el producto de las probabilidades de sus jugadas).

Calidad antes que cantidad:
- Solo entran jugadas con probabilidad (ya corregida) ≥ `leg_min_prob`.
- Un ticket lleva tantas jugadas como quepan sin que su probabilidad conjunta baje de
  `ticket_min_prob`, con un máximo de `max_legs`. Puede llevar una sola jugada.
- Si no hay jugadas que lo merezcan, no se arma ningún ticket.
- Como mucho `max_tickets` tickets pendientes por estrategia, y nunca dos tickets idénticos
  aunque los propongan estrategias distintas.

Reglas de independencia: cada jugada de un ticket es de un partido distinto (si fueran del
mismo partido la probabilidad conjunta no sería el producto) y una estrategia usa cada
partido una sola vez.

Las mismas reglas se simulan semana a semana en el backtest, para tener historial desde el
primer día.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .picks import actual_values, resolve

QUALITY_KEYS = ("leg_min_prob", "ticket_min_prob", "min_lift", "max_legs", "max_tickets")


@dataclass
class Strategy:
    id: str
    name: str
    description: str
    groups: list[str] | None = None  # None = cualquier tipo de jugada
    sort: str = "prob"  # "prob" (más probable) o "lift" (más por encima del promedio de la liga)
    leg_min_prob: float = 0.75
    ticket_min_prob: float = 0.60
    min_lift: float = 0.0
    max_legs: int = 4
    max_tickets: int = 2

    @classmethod
    def from_cfg(cls, cfg: dict, defaults: dict | None = None) -> Strategy:
        keys = ("id", "name", "description", "groups", "sort", *QUALITY_KEYS)
        merged = {**(defaults or {}), **cfg}
        return cls(**{k: merged[k] for k in keys if k in merged})


def load_strategies(cfg: dict) -> list[Strategy]:
    defaults = {k: cfg[k] for k in QUALITY_KEYS if k in cfg}
    return [Strategy.from_cfg(s, defaults) for s in cfg.get("strategies", [])]


def _valid(x) -> bool:
    return x is not None and x == x  # descarta None y NaN


def _lift(c: dict) -> float | None:
    return c["prob"] - c["base"] if _valid(c.get("base")) else None


def _score(c: dict, sort: str) -> float:
    if sort == "lift":
        return _lift(c) or 0.0
    return c["prob"]


def build_ticket(
    candidates: list[dict], strategy: Strategy, used_matches: set[str] | None = None
) -> list[dict] | None:
    """Arma UN ticket de calidad con jugadas de partidos distintos, o None si no lo hay.

    Recorre las jugadas de mejor a peor (según la estrategia) y añade cada una solo si la
    probabilidad conjunta sigue ≥ ticket_min_prob. Las probabilidades de `candidates` deben
    ser ya las definitivas (corregidas)."""
    used = set(used_matches or ())
    pool = []
    for c in candidates:
        if c["match_id"] in used or c["prob"] < strategy.leg_min_prob:
            continue
        if strategy.groups is not None and c["group"] not in strategy.groups:
            continue
        if strategy.min_lift > 0 and (_lift(c) is None or _lift(c) < strategy.min_lift):
            continue
        pool.append(c)
    pool.sort(key=lambda c: (_score(c, strategy.sort), c["prob"]), reverse=True)
    legs: list[dict] = []
    in_ticket: set[str] = set()
    prob = 1.0
    for c in pool:
        if len(legs) == strategy.max_legs:
            break
        if c["match_id"] in in_ticket or prob * c["prob"] < strategy.ticket_min_prob:
            continue
        legs.append(c)
        in_ticket.add(c["match_id"])
        prob *= c["prob"]
    return legs or None


def plan_tickets(
    candidates: list[dict], strategies: list[Strategy], k_strat: dict[str, float],
    used: dict[str, set[str]], slots: dict[str, int], seen: set[frozenset],
) -> list[tuple[Strategy, list[dict]]]:
    """Tickets de todas las estrategias para un conjunto de candidatos (común a producción y
    backtest). `seen`: firmas de tickets ya existentes, para no repetir el mismo ticket."""
    out = []
    for s in strategies:
        adj = adjust_legs(candidates, k_strat.get(s.id, 1.0))
        u = set(used.get(s.id, ()))
        made = 0
        while made < slots.get(s.id, s.max_tickets):
            legs = build_ticket(adj, s, u)
            if legs is None:
                break
            u |= {leg["match_id"] for leg in legs}
            sig = signature(legs)
            if sig in seen:  # otra estrategia ya propuso exactamente este ticket
                continue
            seen.add(sig)
            out.append((s, legs))
            made += 1
    return out


def signature(legs: list[dict]) -> frozenset:
    return frozenset((leg["match_id"], leg["key"]) for leg in legs)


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
    """Tickets nuevos con los partidos que empiezan dentro de `horizon_days`. Una estrategia
    no reutiliza partidos, no supera `max_tickets` tickets sin empezar y no repite un ticket
    existente. Repetir la ejecución no crea duplicados. `strategy_k`: factor de corrección
    aprendido por estrategia en el backtest."""
    soon = [c for c in candidates
            if now < pd.Timestamp(c["kickoff"]) <= now + pd.Timedelta(days=horizon_days)]
    used: dict[str, set[str]] = {}
    slots: dict[str, int] = {}
    for s in strategies:
        mine = [t for t in existing if t["strategy"] == s.id]
        used[s.id] = {leg["match_id"] for t in mine for leg in t["legs"]}
        waiting = sum(min(pd.Timestamp(leg["kickoff"]) for leg in t["legs"]) > now for t in mine)
        slots[s.id] = max(0, s.max_tickets - waiting)
    seen = {signature(t["legs"]) for t in existing}
    k = strategy_k or {}
    return [{**make_ticket(s, legs, created_at), "k": k.get(s.id, 1.0)}
            for s, legs in plan_tickets(soon, strategies, k, used, slots, seen)]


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


def by_legs(tickets: list[dict]) -> list[dict]:
    """¿Rinden mejor los tickets de 1 partido o los de varios? Agrupa por número de jugadas."""
    out = []
    for n in sorted({len(t["legs"]) for t in tickets}):
        g = [t for t in tickets if len(t["legs"]) == n]
        won = sum(bool(t["won"]) for t in g)
        out.append({"legs": n, "tickets": len(g), "won": won, "win_rate": round(won / len(g), 4),
                    "expected": round(float(np.mean([t["prob"] for t in g])), 4)})
    return out


# ------------------------------------------------------------------ backtest
def backtest_tickets(picks: pd.DataFrame, strategies: list[Strategy]) -> dict:
    """Simula las estrategias semana a semana con los candidatos del backtest walk-forward.

    Todas las correcciones (por tipo de jugada y por estrategia) se estiman solo con
    temporadas ANTERIORES a la que se simula, igual que ocurriría en producción.
    """
    if picks.empty:
        return {"strategies": [], "weeks": 0, "by_legs": []}
    picks = picks.copy()
    picks["base"] = pd.to_numeric(picks["base"], errors="coerce")
    picks["prob_raw"] = picks["prob"]
    seasons = sorted(picks["season"].unique())
    # Capa 1: corrección por tipo de jugada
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

    # Capa 2: cada estrategia vuelve a elegir lo más extremo y reintroduce el sesgo. Con las
    # jugadas que ESA estrategia eligió en temporadas anteriores se aprende su propio factor.
    tickets: dict[str, list[dict]] = {s.id: [] for s in strategies}
    legs_hist: dict[str, list[dict]] = {s.id: [] for s in strategies}
    for season in seasons:
        k_strat = {}
        for s in strategies:
            prev = pd.DataFrame(legs_hist[s.id])
            k_strat[s.id] = shrink_factor(prev) if len(prev) >= 40 else 1.0
        season_legs: dict[str, list[dict]] = {s.id: [] for s in strategies}
        for week, g in picks[picks["season"] == season].groupby("week"):
            plan = plan_tickets(g.to_dict("records"), strategies, k_strat, {}, {}, set())
            for s, legs in plan:
                tickets[s.id].append({
                    "season": season, "week": week, "won": all(leg["hit"] for leg in legs),
                    "prob": round(float(np.prod([leg["prob"] for leg in legs])), 4),
                    "legs": [{"label": leg.get("label"), "match": leg.get("match"),
                              "prob": round(leg["prob"], 4), "hit": bool(leg["hit"])} for leg in legs],
                })
                season_legs[s.id] += [{"prob": leg["prob_pick"], "base": leg["base"], "hit": leg["hit"]}
                                      for leg in legs if _valid(leg["base"])]
        for s in strategies:
            legs_hist[s.id] += season_legs[s.id]

    first = seasons[0] if len(seasons) > 1 else None  # sin pasado con qué corregir: no cuenta
    weeks = picks[picks["season"] != first]["week"].nunique()
    out = []
    all_tickets = []
    for s in strategies:
        r = [t for t in tickets[s.id] if t["season"] != first]
        if not r:
            continue
        all_tickets += r
        won = np.array([t["won"] for t in r])
        legs_hit = np.array([leg["hit"] for t in r for leg in t["legs"]])
        hist = pd.DataFrame(legs_hist[s.id])
        out.append({
            "strategy": s.id, "name": s.name, "tickets": int(len(r)), "won": int(won.sum()),
            "win_rate": round(float(won.mean()), 4),
            "expected": round(float(np.mean([t["prob"] for t in r])), 4),
            "legs_hit_rate": round(float(legs_hit.mean()), 4),
            "avg_legs": round(float(np.mean([len(t["legs"]) for t in r])), 2),
            # en qué fracción de las semanas encontró al menos un ticket que lo mereciera
            "weeks_with_ticket": round(len({t["week"] for t in r}) / weeks, 4) if weeks else None,
            "streak_max_lost": _max_streak(~won), "streak_max_won": _max_streak(won),
            "by_legs": by_legs(r),
            # factor que se aplicará a los tickets FUTUROS de esta estrategia
            "k": round(shrink_factor(hist), 3) if len(hist) >= 40 else 1.0,
            "examples": r[-8:][::-1],
        })
    return {"strategies": out, "weeks": int(weeks), "by_legs": by_legs(all_tickets)}


def _adjust(prob: float, base: float | None, k: float) -> float:
    if not _valid(base):
        return float(prob)
    return float(base + k * (prob - base))


def adjust_legs(legs: list[dict], k: float) -> list[dict]:
    """Aplica el factor aprendido de la estrategia: prob_pick = antes, prob = corregida."""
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
