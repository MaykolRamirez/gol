"""Backtesting walk-forward y evaluación de las predicciones publicadas.

Walk-forward: para cada bloque semanal de una temporada de prueba, Dixon-Coles se
ajusta solo con partidos jugados antes del inicio del bloque. El logit ordinal de Elo
y las frecuencias del modelo ingenuo se ajustan solo con temporadas anteriores.

Puntos de comparación:
    naive      frecuencias históricas de 1/X/2 en la liga
    elo        solo Elo (logit ordinal sobre la diferencia de rating)
    dixon_coles el modelo publicado
    bookmaker  cuotas (de cierre cuando existen) sin margen
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import metrics
from .markets import implied_probs, implied_two_way, outcome_probs, over_from_total, over_prob
from .models.counts import TeamCountModel
from .models.dixon_coles import DixonColes
from .models.elo import EloOutcomeModel
from .picks import (
    BaseRates,
    actual_values,
    band_of,
    goal_events,
    resolve,
    select_match_picks,
    stat_events,
)
from .tickets import shrink_factor

MODELS = ["dixon_coles", "elo", "naive", "bookmaker"]


def walk_forward(
    results: pd.DataFrame,
    elo_pre: pd.DataFrame,
    dc_cfg: dict,
    test_seasons: list[int],
    stats_cfg: dict | None = None,
    picks_cfg: dict | None = None,
    picks_out: list[dict] | None = None,
) -> pd.DataFrame:
    """Backtest semanal. Además de 1X2 registra, para cada partido de prueba:
    - goles: P(más de 2.5) de Dixon-Coles, del modelo ingenuo y de las cuotas;
    - cada estadística de `stats_cfg`: total esperado y P(más de la línea principal)
      del modelo de conteo y del modelo ingenuo (media y frecuencia de temporadas previas).
    Si se pasa `picks_out`, añade ahí los destacados que se habrían publicado cada semana
    (misma regla que en producción) y si acertaron.
    """
    stats = (stats_cfg or {}).get("markets", {})
    ridge = (stats_cfg or {}).get("ridge", 1.0)
    df = results.join(elo_pre)
    df["y"] = metrics.outcome_code(df["hg"], df["ag"])
    first_season = int(df["season"].min())
    rows = []
    for season in test_seasons:
        train = df[df["season"] < season]
        test = df[df["season"] == season].sort_values("kickoff")
        if test.empty or train["season"].nunique() < 2:
            continue
        burned = train[train["season"] > first_season]  # el primer año el Elo aún no converge
        elo_model = EloOutcomeModel.fit(burned["elo_home"], burned["elo_away"], burned["y"])
        naive = np.bincount(train["y"], minlength=3) / len(train)
        recent = train[train["season"] >= season - 3]
        naive_over25 = float(((recent["hg"] + recent["ag"]) > 2.5).mean())
        naive_goals = float((recent["hg"] + recent["ag"]).mean())
        base_rates = BaseRates(recent, stats)  # frecuencias SOLO de temporadas anteriores
        units = {"goals": "goles", **{k: c.get("unit", k) for k, c in stats.items()}}
        naive_stats = {}
        for key, cfg in stats.items():
            tot = (recent[cfg["home"]] + recent[cfg["away"]]).dropna()
            naive_stats[key] = (
                (float(tot.mean()), float((tot > cfg["main_line"]).mean())) if len(tot) else (np.nan, np.nan)
            )

        start = test["kickoff"].min().normalize()
        block = ((test["kickoff"] - start).dt.days // 7).to_numpy()
        for b in np.unique(block):
            chunk = test[block == b]
            ref = chunk["kickoff"].min().normalize()
            dc = DixonColes.fit(
                df, ref, xi=dc_cfg["xi"], window_days=dc_cfg["window_days"],
                ridge=dc_cfg["ridge"], max_goals=dc_cfg["max_goals"],
            )
            stat_models = {
                key: TeamCountModel.fit(
                    key, df, cfg["home"], cfg["away"], ref, xi=dc_cfg["xi"],
                    window_days=dc_cfg["window_days"], ridge=ridge,
                )
                for key, cfg in stats.items()
            }
            p_elo = elo_model.predict(chunk["elo_home"], chunk["elo_away"])
            for i, row in enumerate(chunk.itertuples()):
                matrix = dc.score_matrix(row.home, row.away)
                p_dc = outcome_probs(matrix)
                p_bk = implied_probs(row.odds_h, row.odds_d, row.odds_a)
                bk_ou = implied_two_way(row.odds_over25, row.odds_under25)
                rec = {
                    "match_id": row.match_id, "league": row.league, "season": season,
                    "kickoff": row.kickoff, "home": row.home, "away": row.away, "y": row.y,
                    **_cols("dixon_coles", p_dc), **_cols("elo", p_elo[i]),
                    **_cols("naive", naive),
                    **_cols("bookmaker", p_bk if p_bk is not None else [np.nan] * 3),
                    "goals_actual": row.hg + row.ag,
                    "goals_exp": float(sum(dc.expected_goals(row.home, row.away))),
                    "goals_naive_exp": naive_goals,
                    "goals_pover": over_prob(matrix, 2.5),
                    "goals_naive_pover": naive_over25,
                    "goals_book_pover": np.nan if bk_ou is None else bk_ou,
                }
                events = goal_events(matrix, p_bk, bk_ou) if picks_out is not None else []
                for key, cfg in stats.items():
                    model = stat_models[key]
                    actual = getattr(row, cfg["home"]) + getattr(row, cfg["away"])
                    if model is None:
                        exp_t, pover = np.nan, np.nan
                    else:
                        mh, ma = model.expected(row.home, row.away)
                        exp_t = mh + ma
                        ph, pa, total = model.distributions(row.home, row.away)
                        pover = over_from_total(total, cfg["main_line"])
                        if picks_out is not None:
                            events += stat_events(key, ph, pa, total, cfg.get("pick_lines", []))
                    rec |= {
                        f"{key}_actual": actual, f"{key}_exp": exp_t, f"{key}_pover": pover,
                        f"{key}_naive_exp": naive_stats[key][0], f"{key}_naive_pover": naive_stats[key][1],
                    }
                rows.append(rec)
                if picks_out is not None and picks_cfg:
                    # todos los grupos (el mejor suceso de cada uno); match_rank < per_match = top
                    chosen = select_match_picks(
                        base_rates.annotate(events), picks_cfg["min_prob"], picks_cfg["max_prob"],
                        99, min_lift=picks_cfg.get("min_lift", 0.0),
                    )
                    act = actual_values(row, stats)
                    for rank, e in enumerate(chosen):
                        hit = resolve(e, act)
                        if hit is None:
                            continue
                        picks_out.append({
                            "week": f"{season}-{int(b):02d}", "season": season, "match_id": row.match_id,
                            "match": f"{row.home} vs {row.away}", "match_rank": rank,
                            "group": e.group, "key": e.key, "prob": float(e.prob),
                            "label": e.label(row.home, row.away, units),
                            "market": e.market, "base": e.base, "hit": bool(hit),
                        })
    return pd.DataFrame(rows)


def picks_performance(
    picks: list[dict], top_n: int, stat_labels: dict[str, str], exclude: set[str] | None = None,
    per_match: int = 99,
) -> dict:
    """Historial del top: cuántas veces ocurrió lo que el top daba como más probable.
    `exclude`: grupos que producción deja fuera del top (mercados poco fiables).
    `per_match`: cuántos sucesos por partido entran al top (los candidatos traen match_rank)."""
    allc = pd.DataFrame(picks)
    if exclude and not allc.empty:
        allc = allc[~allc["group"].isin(exclude)]
    if allc.empty:
        return {"n": 0}
    df = allc[allc["match_rank"] < per_match].copy() if "match_rank" in allc else allc.copy()
    df["band"] = df["prob"].map(band_of)
    # top semanal: los top_n más probables de cada semana, como se publicarían
    df = df.sort_values(["week", "prob"], ascending=[True, False])
    df["rank"] = df.groupby("week").cumcount() + 1
    top = df[df["rank"] <= top_n]

    def summ(g: pd.DataFrame) -> dict:
        base = g["base"].dropna() if "base" in g else pd.Series(dtype=float)
        return {"n": int(len(g)), "hit_rate": round(float(g["hit"].mean()), 4),
                "avg_prob": round(float(g["prob"].mean()), 4),
                # lo que habría acertado el promedio de la liga en esos mismos sucesos
                "avg_base": None if base.empty else round(float(base.mean()), 4)}

    # Corrección del sesgo de selección ("maldición del ganador"): al quedarse con los sucesos
    # más probables se eligen justo aquellos en que el modelo más se pasó. Se ajusta
    #     p_publicada = base + k · (p_modelo − base)
    # con k estimado por mínimos cuadrados sobre los picks del backtest (0.3 ≤ k ≤ 1).
    # Solo se aplica a predicciones FUTURAS: las métricas del backtest se publican sin ajustar.
    # Se estima con TODOS los candidatos (también los que usan los tickets), y además por tipo
    # de jugada cuando hay datos suficientes: así cada tipo se corrige según su propio historial.
    sel = allc.dropna(subset=["base"]) if "base" in allc else allc.iloc[0:0]
    shrink = None
    if len(sel) >= 100:
        shrink = {
            "k": round(shrink_factor(sel), 3), "n": int(len(sel)),
            "by_group": {
                grp: {"k": round(shrink_factor(g), 3), "n": int(len(g)),
                      "hit_rate": round(float(g["hit"].mean()), 4),
                      "avg_prob": round(float(g["prob"].mean()), 4)}
                for grp, g in sel.groupby("group") if len(g) >= 300
            },
        }

    weeks = top.groupby("week")
    all3 = weeks.apply(lambda g: bool(g.head(3)["hit"].all()) if len(g) >= 3 else np.nan,
                       include_groups=False).dropna()
    exp3 = weeks.apply(lambda g: float(np.prod(g.head(3)["prob"])) if len(g) >= 3 else np.nan,
                       include_groups=False).dropna()
    with_market = top.dropna(subset=["market"])
    labels = {"resultado": "Resultado", "goles": "Goles", **stat_labels}
    return {
        "n": int(len(top)),
        "weeks": int(top["week"].nunique()),
        "top_n": top_n,
        "shrink": shrink,
        "overall": summ(top),
        "by_rank": [{"rank": int(r), **summ(g)} for r, g in top.groupby("rank")],
        "by_band": [{"band": b, **summ(g)} for b, g in top.groupby("band")],
        "by_group": [{"group": k, "label": labels.get(k, k), **summ(g)} for k, g in top.groupby("group")],
        "by_group_band": {
            f"{k}|{b}": summ(g) for (k, b), g in df.groupby(["group", "band"]) if len(g) >= 20
        },
        "top3_all_hit": None if all3.empty else {
            "weeks": int(len(all3)), "rate": round(float(all3.mean()), 4),
            "expected": round(float(exp3.mean()), 4),
        },
        "vs_market": None if len(with_market) < 30 else {
            "n": int(len(with_market)), "hit_rate": round(float(with_market["hit"].mean()), 4),
            "model_prob": round(float(with_market["prob"].mean()), 4),
            "market_prob": round(float(with_market["market"].mean()), 4),
        },
    }


def market_performance(bt: pd.DataFrame, stats_cfg: dict | None) -> list[dict]:
    """Por mercado: error del total esperado y calidad de P(más de la línea), frente al ingenuo."""
    out = []
    if bt.empty:
        return out
    g = bt.dropna(subset=["goals_pover"])
    hit = (g["goals_actual"] > 2.5).to_numpy()
    entry = {
        "key": "goals", "label": "Goles", "line": 2.5, "n": int(len(g)),
        "actual_mean": round(float(g["goals_actual"].mean()), 2),
        "over_rate": round(float(hit.mean()), 4),
        "mae": {
            "model": _mae(g["goals_exp"], g["goals_actual"]),
            "naive": _mae(g["goals_naive_exp"], g["goals_actual"]),
        },
        "over": {
            "model": metrics.binary_summary(g["goals_pover"], hit),
            "naive": metrics.binary_summary(g["goals_naive_pover"], hit),
        },
        "calibration": metrics.binary_calibration(g["goals_pover"], hit),
    }
    with_odds = g.dropna(subset=["goals_book_pover"])
    if len(with_odds) >= 0.5 * len(g):
        h2 = (with_odds["goals_actual"] > 2.5).to_numpy()
        entry["over_vs_bookmaker"] = {
            "n": int(len(with_odds)),
            "model": metrics.binary_summary(with_odds["goals_pover"], h2),
            "bookmaker": metrics.binary_summary(with_odds["goals_book_pover"], h2),
        }
    out.append(entry)

    for key, cfg in (stats_cfg or {}).get("markets", {}).items():
        if f"{key}_pover" not in bt:
            continue
        s = bt.dropna(subset=[f"{key}_pover", f"{key}_actual", f"{key}_naive_pover"])
        if len(s) < 50:
            continue
        hit = (s[f"{key}_actual"] > cfg["main_line"]).to_numpy()
        out.append({
            "key": key, "label": cfg["label"], "line": cfg["main_line"], "n": int(len(s)),
            "actual_mean": round(float(s[f"{key}_actual"].mean()), 2),
            "over_rate": round(float(hit.mean()), 4),
            "mae": {
                "model": _mae(s[f"{key}_exp"], s[f"{key}_actual"]),
                "naive": _mae(s[f"{key}_naive_exp"], s[f"{key}_actual"]),
            },
            "over": {
                "model": metrics.binary_summary(s[f"{key}_pover"], hit),
                "naive": metrics.binary_summary(s[f"{key}_naive_pover"], hit),
            },
            "calibration": metrics.binary_calibration(s[f"{key}_pover"], hit),
        })
    return out


def market_reliability(markets: list[dict]) -> dict[str, dict]:
    """Resume, por mercado, si el modelo le gana al promedio de la liga en el backtest.

    level: "better" (mejora > 1 % en Brier), "similar" o "worse". La web lo muestra junto a
    cada pronóstico para que nadie confunda una estimación ruidosa con una señal fiable.
    """
    out = {}
    for mk in markets:
        model, naive = mk["over"]["model"]["brier"], mk["over"]["naive"]["brier"]
        gain = (naive - model) / naive if naive else 0.0
        level = "better" if gain > 0.01 else "worse" if gain < -0.01 else "similar"
        out[mk["key"]] = {"level": level, "brier_gain": round(gain, 4), "n": mk["n"]}
    return out


def _mae(pred: pd.Series, actual: pd.Series) -> float:
    return round(float(np.mean(np.abs(pred.to_numpy(dtype=float) - actual.to_numpy(dtype=float)))), 3)


def _cols(model: str, p) -> dict[str, float]:
    return {f"{model}_h": float(p[0]), f"{model}_d": float(p[1]), f"{model}_a": float(p[2])}


def probs_of(bt: pd.DataFrame, model: str) -> np.ndarray:
    return bt[[f"{model}_h", f"{model}_d", f"{model}_a"]].to_numpy()


def performance(bt: pd.DataFrame) -> dict:
    """Métricas por modelo, sobre el subconjunto común con cuotas (comparación justa)."""
    if bt.empty:
        return {"overall": {}, "by_season": [], "calibration": {}, "n_matches": 0}
    common = bt.dropna(subset=["bookmaker_h"])
    base = common if len(common) >= 0.5 * len(bt) else bt
    models = MODELS if base is common else [m for m in MODELS if m != "bookmaker"]
    y = base["y"].to_numpy()
    overall = {m: metrics.summary(probs_of(base, m), y) for m in models}
    by_season = []
    for season, g in base.groupby("season"):
        by_season.append({
            "season": f"{season}/{(season + 1) % 100:02d}",
            **{m: metrics.summary(probs_of(g, m), g["y"].to_numpy()) for m in models},
        })
    calib = {
        m: metrics.calibration(probs_of(base, m), y)
        for m in ("dixon_coles", "bookmaker") if m in models
    }
    return {
        "n_matches": int(len(base)),
        "excluded_without_odds": int(len(bt) - len(base)),
        "overall": overall,
        "by_season": by_season,
        "calibration": calib,
    }


def live_picks(log: list[dict], results: pd.DataFrame, stats_markets: dict) -> dict:
    """Aciertos de los sucesos del top PUBLICADOS (última versión antes del partido)."""
    empty = {"n": 0, "hits": 0, "hit_rate": None, "avg_prob": None, "recent": []}
    entries = [e for e in log if e.get("picks")]
    if not entries or results.empty:
        return empty
    df = pd.DataFrame(entries)
    df["predicted_at"] = pd.to_datetime(df["predicted_at"], utc=True)
    df["kickoff"] = pd.to_datetime(df["kickoff"], utc=True)
    df = df[df["predicted_at"] < df["kickoff"]]
    last = df.sort_values("predicted_at").groupby("match_id").tail(1)
    by_id = results.set_index("match_id")
    resolved = []
    for e in last.itertuples():
        if e.match_id not in by_id.index:
            continue
        act = actual_values(by_id.loc[e.match_id], stats_markets)
        for pk in e.picks:
            hit = resolve(pk, act)
            if hit is not None:
                resolved.append({"match_id": e.match_id, "kickoff": e.kickoff.isoformat(),
                                 "home": e.home, "away": e.away, "label": pk["label"],
                                 "prob": pk["prob"], "hit": bool(hit)})
    if not resolved:
        return empty
    hits = sum(r["hit"] for r in resolved)
    return {
        "n": len(resolved), "hits": hits, "hit_rate": round(hits / len(resolved), 4),
        "avg_prob": round(float(np.mean([r["prob"] for r in resolved])), 4),
        "recent": sorted(resolved, key=lambda r: r["kickoff"], reverse=True)[:30],
    }


def live_performance(log: list[dict], results: pd.DataFrame) -> dict:
    """Evalúa las predicciones PUBLICADAS: la última emitida antes del inicio de cada partido."""
    if not log:
        return {"n": 0, "metrics": None, "recent": []}
    entries = pd.DataFrame(log)
    entries["predicted_at"] = pd.to_datetime(entries["predicted_at"], utc=True)
    entries["kickoff"] = pd.to_datetime(entries["kickoff"], utc=True)
    entries = entries[entries["predicted_at"] < entries["kickoff"]]
    last = entries.sort_values("predicted_at").groupby("match_id").tail(1)
    played = last.merge(results[["match_id", "hg", "ag"]], on="match_id", how="inner")
    if played.empty:
        return {"n": 0, "metrics": None, "recent": []}
    p = np.array([[r["home"], r["draw"], r["away"]] for r in played["probs"]])
    y = metrics.outcome_code(played["hg"], played["ag"])
    recent = []
    for row, yi, pi in sorted(
        zip(played.itertuples(), y, p, strict=True), key=lambda t: t[0].kickoff, reverse=True
    )[:30]:
        recent.append({
            "match_id": row.match_id, "kickoff": row.kickoff.isoformat(),
            "home": row.home, "away": row.away, "score": f"{row.hg}-{row.ag}",
            "probs": {"home": pi[0], "draw": pi[1], "away": pi[2]},
            "hit": bool(np.argmax(pi) == yi),
        })
    return {"n": int(len(played)), "metrics": metrics.summary(p, y), "recent": recent}
