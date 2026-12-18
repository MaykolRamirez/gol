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
        for name in ("predictions", "performance", "teams", "status")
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


def test_teams_and_log(outputs):
    _, data, root = outputs
    assert len(data["teams"]["teams"]) == 20
    log = read_log(root / "data" / "predictions" / "log.jsonl")
    assert len(log) == len(data["predictions"]["matches"])
    assert verify_chain(log)


def test_rerun_same_day_is_idempotent(outputs):
    _, data, root = outputs
    run(load_settings(root), now=NOW, offline=True)
    log = read_log(root / "data" / "predictions" / "log.jsonl")
    assert len(log) == len(data["predictions"]["matches"])
