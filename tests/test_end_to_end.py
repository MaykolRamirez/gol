"""Ejecuta el pipeline completo con datos sintéticos (sin red) y valida los JSON."""

import json

import jsonschema
import pytest

from pipeline.config import load_settings
from pipeline.prediction_log import read_log, verify_chain
from pipeline.run import run

from conftest import NOW, ROOT


@pytest.fixture(scope="module")
def outputs(synthetic_root):
    report = run(load_settings(synthetic_root), now=NOW, offline=True)
    data = {
        name: json.loads((synthetic_root / "web" / "data" / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("predictions", "performance", "teams", "status", "picks", "tickets")
    }
    return report, data, synthetic_root


def test_predictions_match_schema(outputs):
    _, data, _ = outputs
    schema = json.loads((ROOT / "schemas" / "predictions.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(data["predictions"], schema)
    matches = data["predictions"]["matches"]
    assert matches, "debería haber próximos partidos"
    for m in matches:
        p = m["probs"]
        assert abs(p["home"] + p["draw"] + p["away"] - 1) < 1e-3
        assert m["kickoff"] > "2026-12-18T11:00:00Z"


def test_backtest_beats_naive_baseline(outputs):
    _, data, _ = outputs
    overall = data["performance"]["leagues"][0]["overall"]
    assert overall["dixon_coles"]["log_loss"] < overall["naive"]["log_loss"]
    # los datos sintéticos traen cuotas "justas", así que el mercado es casi imbatible
    assert overall["bookmaker"]["log_loss"] <= overall["dixon_coles"]["log_loss"] + 0.02


def test_stat_markets_are_published(outputs):
    _, data, _ = outputs
    m = data["predictions"]["matches"][0]
    assert set(m["stats"]) == {"corners", "yellow_cards", "shots", "shots_on_target", "first_half_goals"}
    assert "half_time" in m["stats"]["first_half_goals"]
    assert m["stats"]["corners"]["reliability"]["level"] in {"better", "similar", "worse"}
    assert m["goals"]["reliability"]["n"] > 0
    assert m["goals"]["total_goals"]["lines"][0]["line"] == 0.5
    team = data["teams"]["teams"][0]
    assert {s["key"] for s in team["stat_profile"]} >= {"corners", "yellow_cards"}


def test_stat_markets_beat_naive_in_backtest(outputs):
    """Córners, tiros y goles dependen de los equipos en los datos sintéticos: el modelo debe
    ganarle al ingenuo. Las amarillas sintéticas NO dependen del equipo: no debe empeorar mucho."""
    _, data, _ = outputs
    markets = {m["key"]: m for m in data["performance"]["leagues"][0]["markets"]}
    # En el TOTAL del partido los efectos de ataque y defensa se compensan en parte, así que la
    # mejora puede ser pequeña: se exige no empeorar y, en goles y córners, mejorar en Brier.
    for key in ("goals", "corners", "shots", "shots_on_target"):
        mk = markets[key]
        assert mk["mae"]["model"] <= mk["mae"]["naive"] * 1.01, key
        assert mk["over"]["model"]["brier"] <= mk["over"]["naive"]["brier"] + 0.002, key
    for key in ("goals", "corners"):
        assert markets[key]["over"]["model"]["brier"] < markets[key]["over"]["naive"]["brier"], key
    cards = markets["yellow_cards"]
    assert cards["over"]["model"]["brier"] < cards["over"]["naive"]["brier"] + 0.01
    assert "over_vs_bookmaker" in markets["goals"]


def test_top_picks(outputs):
    _, data, root = outputs
    picks = data["picks"]
    top = picks["top"]
    assert 0 < len(top) <= picks["config"]["top_n"]
    probs = [p["prob"] for p in top]
    assert probs == sorted(probs, reverse=True)
    raw = [p["prob_model"] for p in top]
    assert all(picks["config"]["min_prob"] <= p <= picks["config"]["max_prob"] for p in raw)
    # la probabilidad publicada se corrige hacia la frecuencia de la liga, nunca hacia arriba
    assert all(p["prob"] <= p["prob_model"] + 1e-9 for p in top if p["base"] is not None)
    per_match = {}
    for p in picks["all"]:
        per_match[p["match_id"]] = per_match.get(p["match_id"], 0) + 1
    assert max(per_match.values()) <= picks["config"]["per_match"]
    bt = picks["backtest"]["E0"]
    assert bt["n"] > 100
    # en datos sintéticos (modelo bien especificado) el top debe estar calibrado
    assert abs(bt["overall"]["hit_rate"] - bt["overall"]["avg_prob"]) < 0.05
    # el top debe saber más que el promedio de la liga en esos mismos sucesos
    assert bt["overall"]["hit_rate"] > bt["overall"]["avg_base"] + 0.03
    for p in picks["all"]:
        assert p["base"] is None or p["prob_model"] - p["base"] >= picks["config"]["min_lift"] - 1e-9
    assert 0.3 <= bt["shrink"]["k"] <= 1.0
    excluded_labels = set(bt["excluded"])
    assert not any(p["group_label"] in excluded_labels for p in picks["all"])
    log = read_log(root / "data" / "predictions" / "log.jsonl")
    assert any(e.get("picks") for e in log)


def test_teams_and_log(outputs):
    _, data, root = outputs
    assert len(data["teams"]["teams"]) == 20
    log = read_log(root / "data" / "predictions" / "log.jsonl")
    assert len(log) == len(data["predictions"]["matches"])
    assert verify_chain(log)


def test_tickets(outputs):
    _, data, root = outputs
    t = data["tickets"]
    tickets = t["tickets"]
    assert tickets, "debería haber algún ticket de calidad para los próximos días"
    strat = {s["id"]: s for s in t["strategies"]}
    for tk in tickets:
        s = strat[tk["strategy"]]
        assert 1 <= len(tk["legs"]) <= s["max_legs"]
        assert len({leg["match_id"] for leg in tk["legs"]}) == len(tk["legs"])  # partidos distintos
        assert tk["status"] == "pending"  # aún no se juegan
        assert tk["prob"] >= s["ticket_min_prob"] - 1e-3
        assert all(leg["prob"] >= s["leg_min_prob"] for leg in tk["legs"])
    for s in t["strategies"]:
        mine = [tk for tk in tickets if tk["strategy"] == s["id"]]
        assert len(mine) <= s["max_tickets"]
        ms = [leg["match_id"] for tk in mine for leg in tk["legs"]]
        assert len(ms) == len(set(ms))  # una estrategia no repite partido
    sigs = [frozenset((leg["match_id"], leg["key"]) for leg in tk["legs"]) for tk in tickets]
    assert len(sigs) == len(set(sigs))  # ningún ticket repetido entre estrategias
    log = read_log(root / "data" / "tickets" / "log.jsonl")
    assert len(log) == len(tickets) and verify_chain(log)

    # backtest: los tickets se ganan con la frecuencia anunciada (modelo bien especificado)
    bt = t["backtest"]["E0"]
    assert {s["strategy"] for s in bt["strategies"]} >= {"seguro", "goles", "resultado"}
    for s in bt["strategies"]:
        assert s["tickets"] >= 20
        se = (s["expected"] * (1 - s["expected"]) / s["tickets"]) ** 0.5
        assert abs(s["win_rate"] - s["expected"]) < 4 * se + 0.03, s
    assert sum(r["tickets"] for r in bt["by_legs"]) == sum(s["tickets"] for s in bt["strategies"])
    assert any("backtest" in r for r in t["learning"])


def test_rerun_same_day_is_idempotent(outputs):
    _, data, root = outputs
    run(load_settings(root), now=NOW, offline=True)
    log = read_log(root / "data" / "predictions" / "log.jsonl")
    assert len(log) == len(data["predictions"]["matches"])
    tlog = read_log(root / "data" / "tickets" / "log.jsonl")
    assert len(tlog) == len(data["tickets"]["tickets"])
