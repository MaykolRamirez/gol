import pandas as pd

from pipeline.tickets import (
    Strategy,
    backtest_tickets,
    build_ticket,
    load_strategies,
    new_tickets,
    resolve_tickets,
    shrink_factor,
    summarize,
)

NOW = pd.Timestamp("2026-12-18T11:00:00Z")


def cand(match, group, prob, base=None, kickoff="2026-12-19T15:00:00Z", **kw):
    ev = {"resultado": {"kind": "1x2", "stat": "goals", "side": "home", "line": None, "direction": None},
          "goles": {"kind": "total", "stat": "goals", "side": None, "line": 1.5, "direction": "over"}}[group]
    return {"match_id": match, "group": group, "prob": prob, "base": base, "kickoff": kickoff,
            "key": f"{group}:{match}", "label": f"{group} {match}", "home": "A", "away": "B", **ev, **kw}


def S(**kw):
    return Strategy(**{"id": "s", "name": "S", "description": "", **kw})


def test_ticket_takes_as_many_legs_as_quality_allows():
    cands = [cand("m1", "goles", 0.95), cand("m2", "goles", 0.90), cand("m3", "goles", 0.80),
             cand("m4", "goles", 0.70)]
    # 0.95·0.90 = 0.855 ≥ 0.6; ·0.80 = 0.684 ≥ 0.6; m4 no llega a la calidad mínima de jugada
    legs = build_ticket(cands, S(leg_min_prob=0.75, ticket_min_prob=0.60))
    assert [leg["match_id"] for leg in legs] == ["m1", "m2", "m3"]
    # más exigente: solo cabe un partido
    legs = build_ticket(cands, S(leg_min_prob=0.75, ticket_min_prob=0.88))
    assert [leg["match_id"] for leg in legs] == ["m1"]
    # nada lo merece: no hay ticket
    assert build_ticket(cands, S(leg_min_prob=0.96)) is None
    # tope de jugadas
    assert len(build_ticket(cands, S(leg_min_prob=0.5, ticket_min_prob=0.1, max_legs=2))) == 2


def test_ticket_uses_distinct_matches_and_groups():
    cands = [cand("m1", "goles", 0.95), cand("m1", "resultado", 0.93), cand("m2", "resultado", 0.9)]
    legs = build_ticket(cands, S(ticket_min_prob=0.5))
    assert [leg["match_id"] for leg in legs] == ["m1", "m2"]
    legs = build_ticket(cands, S(groups=["resultado"], ticket_min_prob=0.5))
    assert [leg["key"] for leg in legs] == ["resultado:m1", "resultado:m2"]


def test_lift_strategy_requires_surprise():
    cands = [cand("m1", "goles", 0.9, base=0.88), cand("m2", "goles", 0.7, base=0.4),
             cand("m3", "goles", 0.8, base=0.6), cand("m4", "goles", 0.8)]
    # m1 no sorprende (solo +2 puntos) y m4 no tiene frecuencia de la liga con qué comparar
    legs = build_ticket(cands, S(sort="lift", min_lift=0.15, leg_min_prob=0.65, ticket_min_prob=0.5))
    assert [leg["match_id"] for leg in legs] == ["m2", "m3"]  # 0.7·0.8 = 0.56 ≥ 0.5
    legs = build_ticket(cands, S(sort="lift", min_lift=0.15, leg_min_prob=0.65, ticket_min_prob=0.6))
    assert [leg["match_id"] for leg in legs] == ["m2"]


def test_load_strategies_merges_defaults():
    (a, b) = load_strategies({"leg_min_prob": 0.8, "max_tickets": 1, "strategies": [
        {"id": "a", "name": "A", "description": ""},
        {"id": "b", "name": "B", "description": "", "leg_min_prob": 0.6}]})
    assert (a.leg_min_prob, a.max_tickets, b.leg_min_prob, b.max_tickets) == (0.8, 1, 0.6, 1)


def test_new_tickets_quality_limits_and_idempotence():
    cands = [cand(f"m{i}", "goles", 0.95 - i / 100) for i in range(8)]
    cands.append(cand("far", "goles", 0.99, kickoff="2027-01-30T15:00:00Z"))
    strategies = [S(ticket_min_prob=0.80, max_tickets=2), S(id="t", ticket_min_prob=0.80, max_tickets=5)]
    first = new_tickets(cands, strategies, [], "t0", NOW, 4)
    s_tickets = [t for t in first if t["strategy"] == "s"]
    assert len(s_tickets) == 2  # tope de tickets pendientes
    assert all(t["prob"] >= 0.80 for t in first)
    assert all("far" not in [leg["match_id"] for leg in t["legs"]] for t in first)
    # la estrategia "t" propondría el mismo primer ticket que "s": no se duplica
    sigs = [frozenset(leg["key"] for leg in t["legs"]) for t in first]
    assert len(sigs) == len(set(sigs))
    assert new_tickets(cands, strategies, first, "t1", NOW, 4) == []


def test_resolve_and_summarize():
    t = {"id": "x", "strategy": "s", "prob": 0.5,
         "legs": [cand("m1", "goles", 0.8), cand("m2", "resultado", 0.7), cand("m3", "goles", 0.9)]}
    results = pd.DataFrame({"match_id": ["m1", "m2"], "hg": [2, 1], "ag": [0, 1]})
    (r,) = resolve_tickets([t], results, {}, NOW)
    assert [leg["status"] for leg in r["legs"]] == ["won", "lost", "pending"]
    assert r["status"] == "lost"  # una jugada perdida ya hace perder el ticket
    results = pd.DataFrame({"match_id": ["m1", "m2", "m3"], "hg": [2, 2, 1], "ag": [0, 1, 1]})
    (r,) = resolve_tickets([t], results, {}, NOW)
    assert r["status"] == "won"
    (r,) = resolve_tickets([t], results.iloc[:2], {}, pd.Timestamp("2026-12-25T00:00:00Z"))
    assert r["legs"][2]["status"] == "void" and r["status"] == "void"
    summ = summarize([r], [S()])[0]
    assert summ["void"] == 1 and summ["win_rate"] is None


def test_shrink_factor_detects_overconfidence():
    # el modelo dice 0.9 donde la liga da 0.5, pero acierta 0.7 → k = (0.7-0.5)/(0.9-0.5) = 0.5
    df = pd.DataFrame({"prob": [0.9] * 10, "base": [0.5] * 10, "hit": [1] * 7 + [0] * 3})
    assert abs(shrink_factor(df) - 0.5) < 1e-9


def test_backtest_tickets_by_legs():
    rows = []
    for w in range(4):
        for m, p in enumerate([0.95, 0.9, 0.85, 0.6]):
            rows.append({"week": f"2025-{w:02d}", "season": 2025, "match_id": f"w{w}m{m}", "group": "goles",
                         "key": f"k{m}", "prob": p, "base": None, "hit": m != 1 or w < 2,
                         "label": "x", "match": "A vs B"})
    out = backtest_tickets(pd.DataFrame(rows), [S(ticket_min_prob=0.80, max_tickets=1)])
    (s,) = out["strategies"]
    # cada semana: 0.95·0.90 = 0.855 → ticket de 2 partidos; 0.6 no tiene calidad
    assert s["tickets"] == 4 and s["avg_legs"] == 2
    assert s["won"] == 2  # las semanas 2 y 3 falla m1
    assert out["by_legs"] == [{"legs": 2, "tickets": 4, "won": 2, "win_rate": 0.5, "expected": 0.855}]
