"""Registro de predicciones: archivo JSONL al que solo se le añaden líneas.

Cada línea incluye `prev_hash` y `hash` = sha256(prev_hash + contenido). Si alguien
modifica o borra una predicción antigua, la cadena deja de verificar (`verify_chain`).
Junto con el historial de git, esto permite auditar que la predicción se emitió
antes del partido (`predicted_at` < `kickoff`).

Idempotencia: solo se añade una línea si la predicción de ese partido cambió.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

GENESIS = "0" * 64


def _digest(prev_hash: str, record: dict) -> str:
    body = json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256((prev_hash + body).encode("utf-8")).hexdigest()


def read_log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def verify_chain(entries: list[dict]) -> bool:
    prev = GENESIS
    for e in entries:
        record = {k: v for k, v in e.items() if k not in ("hash", "prev_hash")}
        if e.get("prev_hash") != prev or e.get("hash") != _digest(prev, record):
            return False
        prev = e["hash"]
    return True


def append_chain(path: Path, records: list[dict]) -> int:
    """Añade registros arbitrarios (p. ej. tickets) a un JSONL encadenado con hashes."""
    if not records:
        return 0
    entries = read_log(path)
    prev = entries[-1]["hash"] if entries else GENESIS
    lines = []
    for record in records:
        digest = _digest(prev, record)
        lines.append(json.dumps({**record, "prev_hash": prev, "hash": digest}, ensure_ascii=False))
        prev = digest
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return len(lines)


def _fingerprint(entry: dict) -> tuple:
    # float(): el redondeo de numpy (mitad a par) y el de Python difieren en valores como 0.7085
    p = {k: round(float(v), 3) for k, v in entry["probs"].items()}
    return (entry["model_version"], p["home"], p["draw"], p["away"])


def append_predictions(path: Path, predictions: list[dict], predicted_at: str, model_version: str) -> int:
    """Añade las predicciones nuevas o cambiadas. Devuelve cuántas líneas se escribieron."""
    entries = read_log(path)
    last_by_match = {e["match_id"]: e for e in entries}
    prev = entries[-1]["hash"] if entries else GENESIS
    lines = []
    for p in predictions:
        record = {
            "match_id": p["id"],
            "league": p["league"],
            "kickoff": p["kickoff"],
            "home": p["home"],
            "away": p["away"],
            "predicted_at": predicted_at,
            "model_version": model_version,
            "probs": p["probs"],
            "expected_goals": p["expected_goals"],
            "over_2_5": p["over_2_5"],
            "btts": p["btts"],
            # sucesos del top publicados para este partido (para auditar el historial del top)
            "picks": [
                {k: pk.get(k) for k in ("key", "group", "kind", "stat", "side", "line", "direction",
                                        "prob", "label")}
                for pk in p.get("picks", [])
            ],
        }
        old = last_by_match.get(record["match_id"])
        if old is not None and _fingerprint(old) == _fingerprint(record):
            continue
        digest = _digest(prev, record)
        lines.append(json.dumps({**record, "prev_hash": prev, "hash": digest}, ensure_ascii=False))
        prev = digest
    if lines:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    return len(lines)
