import pandas as pd

from pipeline.tickets import (
    Strategy,
    backtest_tickets,
    build_ticket,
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


def test_build_ticket_uses_distinct_matches_and_respects_groups():
    cands = [cand("m1", "goles", 0.9), cand("m1", "resultado", 0.85), cand("m2", "goles", 0.8),
             cand("m3", "resultado", 0.7), cand("m4", "goles", 0.65)]
    legs = build_ticket(cands, Strategy("s", "S", ""))
    assert [leg["match_id"] for leg in legs] == ["m1", "m2", "m3"]
    legs = build_ticket(cands, Strategy("r", "R", "", groups=["resultado"]))
    assert legs is None  # solo hay 2 partidos con jugada de resultado
    legs = build_ticket(cands, Strategy("g", "G", "", groups=["goles"]))
    assert [leg["match_id"] for leg in legs] == ["m1", "m2", "m4"]


def test_lift_strategy_prefers_surprises():
    cands = [cand("m1", "goles", 0.9, base=0.88), cand("m2", "goles", 0.7, base=0.4),
             cand("m3", "goles", 0.75, base=0.5), cand("m4", "goles", 0.8, base=0.6)]
    legs = build_ticket(cands, Strategy("x", "X", "", sort="lift"))
    assert [leg["match_id"] for leg in legs] == ["m2", "m3", "m4"]


def test_new_tickets_is_idempotent_and_respects_horizon():
    cands = [cand(f"m{i}", "goles", 0.9 - i / 100) for i in range(7)]
    cands.append(cand("far", "goles", 0.95, kickoff="2027-01-30T15:00:00Z"))
    s = [Strategy("s", "S", "")]
    first = new_tickets(cands, s, [], "t0", NOW, 4)
    assert len(first) == 2  # 7 partidos → 2 tickets de 3 (sobra uno); el lejano no entra
    assert all("far" not in [leg["match_id"] for leg in t["legs"]] for t in first)
    assert new_tickets(cands, s, first, "t1", NOW, 4) == []


def test_resolve_and_summarize():
    t = {"id": "x", "strategy": "s", "prob": 0.5,
         "legs": [cand("m1", "goles", 0.8), cand("m2", "resultado", 0.7), cand("m3", "goles", 0.9)]}
    results = pd.DataFrame({"match_id": ["m1", "m2"], "hg": [2, 1], "ag": [0, 1]})
    # m3 aún sin jugar → pendiente
    (r,) = resolve_tickets([t], results, {}, NOW)
    assert [leg["status"] for leg in r["legs"]] == ["won", "lost", "pending"]
    assert r["status"] == "lost"  # una jugada perdida ya hace perder el ticket
    results = pd.DataFrame({"match_id": ["m1", "m2", "m3"], "hg": [2, 2, 1], "ag": [0, 1, 1]})
    (r,) = resolve_tickets([t], results, {}, NOW)
    assert r["status"] == "won"
    # partido aplazado: la jugada se anula a los 3 días
    (r,) = resolve_tickets([t], results.iloc[:2], {}, pd.Timestamp("2026-12-25T00:00:00Z"))
    assert r["legs"][2]["status"] == "void" and r["status"] == "void"
    summ = summarize([r], [Strategy("s", "S", "")])[0]
    assert summ["void"] == 1 and summ["win_rate"] is None


def test_shrink_factor_detects_overconfidence():
    # el modelo dice 0.9 donde la liga da 0.5, pero acierta 0.7 → k = (0.7-0.5)/(0.9-0.5) = 0.5
    df = pd.DataFrame({"prob": [0.9] * 10, "base": [0.5] * 10, "hit": [1] * 7 + [0] * 3})
    assert abs(shrink_factor(df) - 0.5) < 1e-9


def test_backtest_tickets_counts_weeks():
    rows = []
    for w in range(4):
        for m in range(6):
            rows.append({"week": f"2025-{w:02d}", "season": 2025, "match_id": f"w{w}m{m}", "group": "goles",
                         "prob": 0.8, "base": 0.7, "hit": m != 0, "label": "x", "match": "A vs B"})
    out = backtest_tickets(pd.DataFrame(rows), [Strategy("s", "S", "")])
    (s,) = out["strategies"]
    assert s["tickets"] == 8  # 2 tickets por semana
    assert s["won"] == 4  # el ticket que lleva el partido m0 pierde
    assert s["legs_hit_rate"] == round(20 / 24, 4)
