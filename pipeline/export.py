"""Genera los JSON que consume la web (contrato en schemas/)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from . import features
from .models.dixon_coles import DixonColes

SCHEMA_VERSION = 1
DISCLAIMER = "Proyecto educativo/estadístico. No es asesoría de apuestas."


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1, default=_default)


def _default(o):
    if isinstance(o, pd.Timestamp):
        return o.isoformat().replace("+00:00", "Z")
    if hasattr(o, "item"):
        return o.item()
    raise TypeError(f"No serializable: {type(o)}")


def teams_payload(
    league_id: str, results: pd.DataFrame, elo: dict[str, float], elo_hist: pd.DataFrame,
    dc: DixonColes, now: pd.Timestamp, stats_markets: dict | None = None, history_seasons: int = 3,
) -> list[dict]:
    season = int(results["season"].max())
    this_season = results[results["season"] == season]
    current = sorted(set(results.loc[results["season"] == season, "home"])
                     | set(results.loc[results["season"] == season, "away"]))
    since = results.loc[results["season"] >= season - history_seasons + 1, "kickoff"].min()
    ranking = sorted(current, key=lambda t: elo.get(t, 0), reverse=True)
    out = []
    for team in current:
        all_m = features.team_matches(results, team, now)
        this = all_m[all_m["season"] == season]
        hist = elo_hist[(elo_hist["team"] == team) & (elo_hist["kickoff"] >= since)]
        att, dfn = dc._params(team)
        out.append({
            "name": team,
            "league": league_id,
            "elo": round(elo.get(team, 0.0), 1),
            "elo_rank": ranking.index(team) + 1,
            # multiplicadores frente a un equipo medio: ataque > 1 marca más;
            # defensa < 1 recibe menos goles
            "attack": round(_exp(att), 3),
            "defence": round(_exp(dfn), 3),
            "form": features.form_string(all_m, 5),
            "stat_profile": stat_profile(this_season, team, stats_markets or {}),
            "season_record": features.record(this).as_dict(),
            "home_record": features.record(this[this["venue"] == "home"]).as_dict(),
            "away_record": features.record(this[this["venue"] == "away"]).as_dict(),
            "last_matches": [
                {"kickoff": r.kickoff, "opponent": r.opponent, "venue": r.venue,
                 "score": f"{r.gf}-{r.ga}", "result": r.result}
                for r in all_m.head(8).itertuples()
            ],
            "elo_history": [
                {"date": f"{k:%Y-%m-%d}", "elo": round(v, 1)}
                for k, v in zip(hist["kickoff"], hist["elo"], strict=True)
            ],
        })
    return sorted(out, key=lambda t: t["elo_rank"])


def stat_profile(season_results: pd.DataFrame, team: str, stats_markets: dict) -> list[dict]:
    """Promedio por partido a favor / en contra de cada estadística en la temporada actual."""
    out = []
    home = season_results[season_results["home"] == team]
    away = season_results[season_results["away"] == team]
    for key, cfg in stats_markets.items():
        h, a = cfg["home"], cfg["away"]
        favor = pd.concat([home[h], away[a]]).dropna()
        contra = pd.concat([home[a], away[h]]).dropna()
        if len(favor) == 0:
            continue
        out.append({
            "key": key, "label": cfg["label"], "matches": int(len(favor)),
            "for": round(float(favor.mean()), 2), "against": round(float(contra.mean()), 2),
            "league_avg": round(float(pd.concat([season_results[h], season_results[a]]).mean()), 2),
        })
    return out


def _exp(x: float) -> float:
    import math

    return math.exp(x)
