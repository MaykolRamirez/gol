import json

from pipeline.prediction_log import append_predictions, read_log, verify_chain


def _pred(mid: str, home: float) -> dict:
    return {
        "id": mid, "league": "E0", "kickoff": "2026-12-20T15:00:00Z", "home": "A", "away": "B",
        "probs": {"home": home, "draw": 0.3, "away": round(0.7 - home, 4)},
        "expected_goals": {"home": 1.4, "away": 1.1}, "over_2_5": 0.5, "btts": 0.5,
    }


def test_log_is_idempotent_and_chained(tmp_path):
    path = tmp_path / "log.jsonl"
    preds = [_pred("E0-2026-12-20-a-b", 0.45), _pred("E0-2026-12-20-c-d", 0.40)]
    assert append_predictions(path, preds, "2026-12-18T11:00:00Z", "1.0.0") == 2
    # misma ejecución repetida: no duplica
    assert append_predictions(path, preds, "2026-12-18T12:00:00Z", "1.0.0") == 0
    # la predicción cambió: se añade una línea nueva, sin tocar la anterior
    preds[0] = _pred("E0-2026-12-20-a-b", 0.50)
    assert append_predictions(path, preds, "2026-12-19T11:00:00Z", "1.0.0") == 1
    entries = read_log(path)
    assert len(entries) == 3
    assert verify_chain(entries)


def test_tampering_is_detected(tmp_path):
    path = tmp_path / "log.jsonl"
    append_predictions(path, [_pred("E0-x-a-b", 0.45), _pred("E0-x-c-d", 0.4)], "t", "1.0.0")
    entries = read_log(path)
    entries[0]["probs"]["home"] = 0.99
    assert not verify_chain(entries)
    entries = read_log(path)
    assert not verify_chain(entries[1:])  # borrar una línea también rompe la cadena
    assert json.loads(path.read_text(encoding="utf-8").splitlines()[0])["prev_hash"] == "0" * 64
