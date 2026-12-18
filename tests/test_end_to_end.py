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
