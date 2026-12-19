import numpy as np
import pandas as pd

from pipeline.evaluate import live_picks, picks_performance
from pipeline.models.dixon_coles import DixonColes
from pipeline.picks import (
    BaseRates,
    Event,
    apply_shrink,
    band_of,
    goal_events,
    learn_shrink,
    resolve,
    select_match_picks,
    shrink_k,
    stat_events,
)
from pipeline.tickets import adjust_legs

UNITS = {"goals": "goles", "corners": "córners"}


def _matrix():
    dc = DixonColes(["A", "B"], np.array([0.3, -0.3]), np.array([-0.2, 0.2]), 0.25, -0.05)
    return dc.score_matrix("A", "B")


def test_goal_events_are_consistent():
    ev = {e.key: e for e in goal_events(_matrix())}
    p = lambda k: ev[k].prob  # noqa: E731
    assert abs(p("1x2:goals:home::") + p("1x2:goals:draw::") + p("1x2:goals:away::") - 1) < 1e-9
    assert abs(p("dc:goals:1X::") - p("1x2:goals:home::") - p("1x2:goals:draw::")) < 1e-9
    assert abs(p("total:goals::2.5:over") + p("total:goals::2.5:under") - 1) < 1e-9
    assert p("total:goals::1.5:over") > p("total:goals::2.5:over") > p("total:goals::3.5:over")


def test_labels_in_spanish():
    e = Event("corners", "total", "corners", None, 8.5, "over", 0.7)
    assert e.label("Arsenal", "Chelsea", UNITS) == "Más de 8.5 córners"
    e = Event("goles", "team_total", "goals", "away", 0.5, "over", 0.7)
    assert e.label("Arsenal", "Chelsea", UNITS) == "Chelsea marca"
    e = Event("resultado", "dc", "goals", "1X", None, None, 0.8)
    assert e.label("Arsenal", "Chelsea", UNITS) == "Arsenal o empate"


def test_resolve_events():
    act = {"goals": (2, 1), "corners": (6, 3)}
    assert resolve(Event("resultado", "1x2", "goals", "home", None, None, 0.5), act) is True
    assert resolve(Event("resultado", "dc", "goals", "X2", None, None, 0.5), act) is False
    assert resolve(Event("goles", "btts", "goals", "yes", None, None, 0.5), act) is True
    assert resolve(Event("goles", "total", "goals", None, 2.5, "over", 0.5), act) is True
    assert resolve(Event("goles", "team_total", "goals", "away", 1.5, "under", 0.5), act) is True
    assert resolve(Event("corners", "total", "corners", None, 9.5, "under", 0.5), act) is True
    assert resolve(Event("corners", "most", "corners", "home", None, None, 0.5), act) is True
    # dato faltante → None (no cuenta ni como acierto ni como fallo)
    assert resolve(Event("yellow_cards", "total", "yellow_cards", None, 3.5, "over", 0.5), act) is None
    assert resolve(Event("corners", "most", "corners", "home", None, None, 0.5),
                   {"corners": (float("nan"), 2)}) is None


def test_selection_respects_band_group_and_limit():
    ev = [
        Event("resultado", "dc", "goals", "1X", None, None, 0.85),
        Event("resultado", "1x2", "goals", "home", None, None, 0.66),
        Event("goles", "total", "goals", None, 0.5, "over", 0.95),  # casi seguro: fuera
        Event("goles", "total", "goals", None, 1.5, "over", 0.78),
        Event("corners", "total", "corners", None, 7.5, "over", 0.80),
        Event("yellow_cards", "total", "yellow_cards", None, 2.5, "over", 0.88),
    ]
    picks = select_match_picks(ev, 0.62, 0.90, per_match=2)
    assert [p.group for p in picks] == ["yellow_cards", "resultado"]
    assert picks[1].side == "1X"  # el mejor del grupo resultado
    picks = select_match_picks(ev, 0.62, 0.90, per_match=3, exclude={"yellow_cards"})
    assert [p.group for p in picks] == ["resultado", "corners", "goles"]


def test_stat_events_lines_monotonic():
    total = np.array([0.05, 0.1, 0.2, 0.3, 0.2, 0.1, 0.05])
    ph = np.array([0.5, 0.3, 0.2])
    ev = [e for e in stat_events("corners", ph, ph, total, [1.5, 2.5, 3.5, 4.5])
          if e.kind == "total" and e.direction == "over"]
    assert [e.line for e in ev] == [1.5, 2.5, 3.5, 4.5]
    overs = [e.prob for e in ev]
    assert overs == sorted(overs, reverse=True)
    assert abs(ev[1].prob - total[3:].sum()) < 1e-12


def test_base_rates_and_min_lift():
    matches = pd.DataFrame({"hg": [2, 1, 0, 3] * 20, "ag": [1, 1, 0, 2] * 20,
                            "corners_h": [6.0, 4, 5, 7] * 20, "corners_a": [3.0, 5, 2, 4] * 20})
    base = BaseRates(matches, {"corners": {"home": "corners_h", "away": "corners_a"}})
    home_win = Event("resultado", "1x2", "goals", "home", None, None, 0.7)
    over15 = Event("goles", "total", "goals", None, 1.5, "over", 0.7)
    assert base.rate(home_win) == 0.5
    assert base.rate(over15) == 0.75  # totales 3, 2, 0, 5
    assert base.rate(Event("corners", "total", "corners", None, 8.5, "over", 0.7)) == 0.75
    assert base.rate(Event("yellow_cards", "total", "yellow_cards", None, 3.5, "over", 0.7)) is None
    # un suceso que el modelo ve igual que el promedio no entra con min_lift
    common = Event("corners", "total", "corners", None, 8.5, "over", 0.78)
    picked = select_match_picks(base.annotate([home_win, common]), 0.62, 0.92, 2, min_lift=0.05)
    assert [e.group for e in picked] == ["resultado"]


def test_band_of():
    assert band_of(0.65) == "60-70" and band_of(0.80) == "80-90" and band_of(0.5) == "<60"


def test_picks_performance_counts_top_per_week():
    rng = np.random.default_rng(0)
    picks = []
    for w in range(20):
        for i in range(15):
            p = rng.uniform(0.62, 0.9)
            picks.append({"week": f"2025-{w:02d}", "season": 2025, "match_id": f"m{w}-{i}",
                          "group": "goles" if i % 2 else "corners", "key": "k", "prob": p,
                          "market": None, "hit": bool(rng.random() < p)})
    perf = picks_performance(picks, top_n=10, stat_labels={"corners": "Córners"})
    assert perf["n"] == 200 and perf["weeks"] == 20
    assert abs(perf["overall"]["hit_rate"] - perf["overall"]["avg_prob"]) < 0.1
    assert [r["rank"] for r in perf["by_rank"]] == list(range(1, 11))
    assert perf["top3_all_hit"]["weeks"] == 20
    excluded = picks_performance(picks, 10, {}, exclude={"corners"})
    assert {g["group"] for g in excluded["by_group"]} == {"goles"}


def test_live_picks_resolves_published_top():
    log = [{
        "match_id": "E0-2026-12-20-a-b", "kickoff": "2026-12-20T15:00:00Z", "home": "A", "away": "B",
        "predicted_at": "2026-12-18T11:00:00Z",
        "picks": [
            {"key": "x", "group": "goles", "kind": "total", "stat": "goals", "side": None, "line": 1.5,
             "direction": "over", "prob": 0.78, "label": "Más de 1.5 goles"},
            {"key": "y", "group": "corners", "kind": "total", "stat": "corners", "side": None, "line": 8.5,
             "direction": "over", "prob": 0.7, "label": "Más de 8.5 córners"},
        ],
    }]
    results = pd.DataFrame([{"match_id": "E0-2026-12-20-a-b", "hg": 1, "ag": 1,
                             "corners_h": 3.0, "corners_a": 4.0}])
    out = live_picks(log, results, {"corners": {"home": "corners_h", "away": "corners_a"}})
    assert out["n"] == 2 and out["hits"] == 1
    hits = {r["label"]: r["hit"] for r in out["recent"]}
    assert hits == {"Más de 1.5 goles": True, "Más de 8.5 córners": False}


# ------------------------------------------------------------------ corrección k compartida
def test_apply_shrink_scalar_and_vector_agree():
    assert abs(apply_shrink(0.9, 0.7, 0.5) - 0.8) < 1e-12
    assert apply_shrink(0.9, None, 0.5) == 0.9
    assert apply_shrink(0.9, float("nan"), 0.5) == 0.9
    out = apply_shrink(pd.Series([0.9, 0.9]), pd.Series([0.7, None]), pd.Series([0.5, 0.5]))
    assert np.allclose(out, [0.8, 0.9])


def test_learn_shrink_thresholds_and_group_fallback():
    rng = np.random.default_rng(0)
    few = pd.DataFrame({"prob": [0.8] * 99, "base": [0.6] * 99, "hit": [1] * 99, "group": ["goles"] * 99})
    assert learn_shrink(few) is None
    assert shrink_k(None, "goles") == 1.0
    n_g, n_c = 400, 150  # goles tiene su propio k; corners usa el global
    hist = pd.DataFrame({
        "prob": np.full(n_g + n_c, 0.8), "base": np.full(n_g + n_c, 0.6),
        "hit": rng.random(n_g + n_c) < 0.7, "group": ["goles"] * n_g + ["corners"] * n_c,
    })
    shrink = learn_shrink(hist)
    assert set(shrink["by_group"]) == {"goles"}
    assert shrink_k(shrink, "goles") == shrink["by_group"]["goles"]["k"]
    assert shrink_k(shrink, "corners") == shrink["k"]


def test_production_and_ticket_adjustment_use_same_formula():
    leg = {"prob": 0.9, "base": 0.7}
    assert adjust_legs([leg], 0.5)[0]["prob"] == round(apply_shrink(0.9, 0.7, 0.5), 4)
