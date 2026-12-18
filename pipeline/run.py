"""Orquestador del pipeline completo.

Uso:
    python -m pipeline.run            # descarga, evalúa, predice y exporta
    python -m pipeline.run --offline  # solo usa los datos en caché (data/raw)
    python -m pipeline.run --no-log   # no añade predicciones al registro (pruebas locales)

Orden: fetch → clean → elo → evaluate (backtest + predicciones publicadas)
       → train (Dixon-Coles con todos los datos) → predict → registrar → export
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from . import MODEL_VERSION, evaluate, fetch
from .clean import build_fixtures, build_results
from .config import Settings, load_settings, season_start_year
from .export import DISCLAIMER, SCHEMA_VERSION, teams_payload, write_json
from .models.counts import TeamCountModel
from .models.dixon_coles import DixonColes
from .models.elo import EloConfig, run_elo
from .picks import BaseRates, band_of, select_match_picks
from .predict import predict_fixtures
from .prediction_log import append_chain, append_predictions, read_log, verify_chain
from .report import RunReport
from .tickets import backtest_tickets, load_strategies, new_tickets, resolve_tickets, summarize


def run(
    settings: Settings,
    now: datetime | None = None,
    offline: bool = False,
    write_log: bool = True,
    report: RunReport | None = None,
) -> RunReport:
    report = report or RunReport()
    now = now or datetime.now(UTC)
    now_ts = pd.Timestamp(now)
    generated_at = now_ts.strftime("%Y-%m-%dT%H:%M:%SZ")
    elo_cfg = EloConfig(**settings.model["elo"])
    dc_cfg = settings.model["dixon_coles"]
    stats_cfg = settings.model.get("stats", {})
    stats_markets = stats_cfg.get("markets", {})
    picks_cfg = settings.model.get(
        "picks", {"min_prob": 0.62, "max_prob": 0.90, "per_match": 2, "top_n": 10}
    )
    labels = {"resultado": "Resultado", "goles": "Goles", **{k: c["label"] for k, c in stats_markets.items()}}
    units = {"goals": "goles", **{k: c.get("unit", c["label"].lower()) for k, c in stats_markets.items()}}

    fixtures_text: dict[str, str | None] = {}
    all_predictions: list[dict] = []
    all_results: list[pd.DataFrame] = []
    teams: list[dict] = []
    perf_leagues: list[dict] = []
    leagues_meta: list[dict] = []
    tickets_cfg = settings.model.get("tickets", {})
    strategies = load_strategies(tickets_cfg)
    tickets_bt: dict[str, dict] = {}

    for league in settings.leagues:
        raw = fetch.fetch_league(settings, league, report, now=now, offline=offline)
        results = build_results(raw, league, settings.aliases, report)
        if len(results) < 500:
            report.warn(f"{league.id}: solo {len(results)} partidos; se omite la liga")
            continue
        report.info(f"{league.name}: {len(results)} partidos históricos "
                    f"({results['season'].min()}–{results['season'].max()})")

        elo_pre, elo_ratings, elo_hist = run_elo(results, elo_cfg)

        current = season_start_year(now)
        test_seasons = list(range(current - league.backtest_seasons, current + 1))
        picks_bt: list[dict] = []
        bt = evaluate.walk_forward(results, elo_pre, dc_cfg, test_seasons, stats_cfg, picks_cfg, picks_bt)
        perf = evaluate.performance(bt)
        perf["markets"] = evaluate.market_performance(bt, stats_cfg)
        perf_leagues.append({"league": league.id, "league_name": league.name, **perf})
        if perf["overall"]:
            o = perf["overall"]
            line = ", ".join(f"{m}: {v['log_loss']}" for m, v in o.items())
            report.info(f"{league.name} backtest ({perf['n_matches']} partidos) log loss → {line}")
        for mk in perf["markets"]:
            b_model, b_naive = mk["over"]["model"]["brier"], mk["over"]["naive"]["brier"]
            report.info(f"{league.name} · {mk['label']} más de {mk['line']}: Brier modelo {b_model} "
                        f"vs ingenuo {b_naive} ({mk['n']} partidos)")

        dc = DixonColes.fit(
            results, now_ts, xi=dc_cfg["xi"], window_days=dc_cfg["window_days"],
            ridge=dc_cfg["ridge"], max_goals=dc_cfg["max_goals"],
        )
        stat_models = {
            key: TeamCountModel.fit(
                key, results, cfg["home"], cfg["away"], now_ts, xi=dc_cfg["xi"],
                window_days=dc_cfg["window_days"], ridge=stats_cfg.get("ridge", 1.0),
            )
            for key, cfg in stats_markets.items()
        }
        missing = [k for k, v in stat_models.items() if v is None]
        if missing:
            report.warn(f"{league.id}: sin datos suficientes para {', '.join(missing)}")

        if league.source not in fixtures_text:
            fixtures_text[league.source] = fetch.fetch_fixtures(
                settings, league.source, report, offline=offline
            )
        fixtures = build_fixtures(fixtures_text[league.source], league, settings.aliases, now_ts)
        fixtures = fixtures[fixtures["kickoff"] <= now_ts + pd.Timedelta(days=14)]
        preds = predict_fixtures(
            fixtures, results, dc, elo_ratings, elo_cfg, league.name,
            stat_models=stat_models, stat_labels={k: c["label"] for k, c in stats_markets.items()},
            pick_lines={k: c.get("pick_lines", []) for k, c in stats_markets.items()},
        )
        base_rates = BaseRates(results[results["season"] >= current - 3], stats_markets)
        reliability = evaluate.market_reliability(perf["markets"])
        # Los mercados que en el backtest son peores que el promedio de la liga no entran al top
        exclude = {k for k, v in reliability.items() if k != "goals" and v["level"] == "worse"}
        pperf = evaluate.picks_performance(
            picks_bt, picks_cfg["top_n"], labels, exclude, picks_cfg["per_match"]
        )
        pperf["excluded"] = [labels.get(k, k) for k in sorted(exclude)]
        perf_leagues[-1]["picks"] = pperf
        bt_df = pd.DataFrame(picks_bt)
        if not bt_df.empty:
            bt_df = bt_df[~bt_df["group"].isin(exclude)]
        tickets_bt[league.id] = backtest_tickets(bt_df, strategies)
        shrink = pperf.get("shrink") or {}
        if pperf.get("n"):
            o = pperf["overall"]
            report.info(f"{league.name} · top {picks_cfg['top_n']} semanal en el backtest: acertó "
                        f"{o['hit_rate']:.1%} (probabilidad media {o['avg_prob']:.1%}, {o['n']} sucesos)")
        for p in preds:
            for key, block in p["stats"].items():
                block["reliability"] = reliability.get(key)
            p["goals"]["reliability"] = reliability.get("goals")
            # el mejor suceso de cada tipo de jugada: los primeros per_match van al top,
            # todos sirven como candidatos para los tickets
            chosen = select_match_picks(
                base_rates.annotate(p.pop("_events")), picks_cfg["min_prob"], picks_cfg["max_prob"],
                99, exclude, picks_cfg.get("min_lift", 0.0),
            )
            cands = []
            for e in chosen:
                band = band_of(e.prob)
                d = e.as_dict(p["home"], p["away"], units)
                # "prob" publicada = corregida por el sesgo de selección; "prob_model" = la del modelo.
                # El factor se aprende del historial de cada tipo de jugada (si hay datos) o global.
                k = (shrink.get("by_group", {}).get(e.group) or shrink).get("k", 1.0)
                d["prob_model"] = d["prob"]
                d["shrink_k"] = k
                if e.base is not None:
                    d["prob"] = round(float(e.base + k * (e.prob - e.base)), 4)
                cands.append({
                    **d, "band": band,
                    "track": pperf.get("by_group_band", {}).get(f"{e.group}|{band}"),
                    "group_label": labels.get(e.group, e.group),
                })
            cands.sort(key=lambda c: c["prob"], reverse=True)
            p["picks"] = cands[: picks_cfg["per_match"]]
            p["_candidates"] = cands
        report.info(f"{league.name}: {len(preds)} próximos partidos pronosticados")
        all_predictions += preds
        all_results.append(results)
        teams += teams_payload(league.id, results, elo_ratings, elo_hist, dc, now_ts, stats_markets)
        leagues_meta.append({"id": league.id, "name": league.name, "country": league.country})

    ticket_cands = [
        {**c, "match_id": p["id"], "home": p["home"], "away": p["away"], "kickoff": p["kickoff"],
         "league": p["league"]}
        for p in all_predictions for c in p.pop("_candidates", [])
    ]

    # ---------------------------------------------------- registro y predicciones publicadas
    log_path = settings.paths.predictions_log
    if write_log and all_predictions:
        n = append_predictions(log_path, all_predictions, generated_at, MODEL_VERSION)
        report.info(f"Registro de predicciones: {n} líneas nuevas")
    log = read_log(log_path)
    if log and not verify_chain(log):
        report.warn("¡La cadena de hashes del registro de predicciones NO verifica!")
    results_all = pd.concat(all_results, ignore_index=True) if all_results else pd.DataFrame(
        columns=["match_id", "hg", "ag"]
    )
    live = evaluate.live_performance(log, results_all)
    live["picks"] = evaluate.live_picks(log, results_all, stats_markets)

    # ---------------------------------------------------- top global de sucesos más probables
    candidates = [
        {**pk, "match_id": p["id"], "home": p["home"], "away": p["away"], "kickoff": p["kickoff"],
         "league": p["league"], "league_name": p["league_name"]}
        for p in all_predictions for pk in p.get("picks", [])
    ]
    top = sorted(candidates, key=lambda c: c["prob"], reverse=True)[: picks_cfg["top_n"]]
    for i, c in enumerate(top, 1):
        c["rank"] = i

    # ---------------------------------------------------- tickets simulados
    tlog_path = settings.paths.tickets_log
    tlog = read_log(tlog_path)
    if write_log and strategies:
        # factor por estrategia (si hay varias ligas, el de la primera con backtest)
        strategy_k: dict[str, float] = {}
        for bt_league in tickets_bt.values():
            for s in bt_league.get("strategies", []):
                strategy_k.setdefault(s["strategy"], s["k"])
        fresh = new_tickets(ticket_cands, strategies, tlog, generated_at, now_ts,
                            tickets_cfg.get("horizon_days", 4), strategy_k)
        if fresh:
            append_chain(tlog_path, fresh)
            report.info(f"Tickets simulados: {len(fresh)} nuevos")
            tlog = read_log(tlog_path)
    if tlog and not verify_chain(tlog):
        report.warn("¡La cadena de hashes del registro de tickets NO verifica!")
    resolved = resolve_tickets(tlog, results_all, stats_markets, now_ts)
    tickets_live = summarize(resolved, strategies)
    learning = _learning(perf_leagues, resolved, labels)

    # ---------------------------------------------------- exportación
    out = settings.paths.web_data
    write_json(out / "predictions.json", {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "model_version": MODEL_VERSION,
        "disclaimer": DISCLAIMER,
        "leagues": leagues_meta,
        "matches": sorted(all_predictions, key=lambda p: p["kickoff"]),
    })
    write_json(out / "performance.json", {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "model_version": MODEL_VERSION,
        "leagues": perf_leagues,
        "live": live,
    })
    write_json(out / "picks.json", {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "disclaimer": DISCLAIMER,
        "config": picks_cfg,
        "top": top,
        "all": sorted(candidates, key=lambda c: c["prob"], reverse=True),
        "backtest": {p["league"]: p.get("picks") for p in perf_leagues},
        "live": live["picks"],
    })
    write_json(out / "tickets.json", {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "disclaimer": DISCLAIMER,
        "config": {k: v for k, v in tickets_cfg.items() if k != "strategies"},
        "strategies": [
            {"id": s.id, "name": s.name, "description": s.description, "leg_min_prob": s.leg_min_prob,
             "ticket_min_prob": s.ticket_min_prob, "max_legs": s.max_legs, "max_tickets": s.max_tickets}
            for s in strategies
        ],
        "live": tickets_live,
        "tickets": sorted(
            resolved, key=lambda t: (min(leg["kickoff"] for leg in t["legs"]), t["strategy"]), reverse=True
        )[:300],
        "backtest": tickets_bt,
        "learning": learning,
    })
    write_json(out / "teams.json", {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "teams": teams,
    })
    write_json(out / "status.json", {
        "generated_at": generated_at,
        "warnings": report.warnings,
    })
    report.info(f"JSON exportados en {out}")
    return report


def _learning(perf_leagues: list[dict], resolved: list[dict], labels: dict[str, str]) -> list[dict]:
    """Diagnóstico por tipo de jugada: cuánto prometía el modelo, cuánto acertó y qué
    corrección (k) se le aplica ahora. k < 1 = el modelo exageraba y se modera;
    se reestima en cada ejecución, a medida que se acumulan semanas jugadas."""
    rows: dict[str, dict] = {}
    for pl in perf_leagues:
        for grp, v in ((pl.get("picks") or {}).get("shrink") or {}).get("by_group", {}).items():
            rows.setdefault(grp, {"group": grp, "label": labels.get(grp, grp)})["backtest"] = v
    for t in resolved:
        for leg in t["legs"]:
            if leg["status"] not in ("won", "lost"):
                continue
            grp = leg["group"]
            r = rows.setdefault(grp, {"group": grp, "label": labels.get(grp, grp)})
            live = r.setdefault("live", {"n": 0, "hits": 0, "sum_prob": 0.0})
            live["n"] += 1
            live["hits"] += leg["status"] == "won"
            live["sum_prob"] += leg["prob"]
    for r in rows.values():
        if "live" in r:
            lv = r["live"]
            r["live"] = {"n": lv["n"], "hit_rate": round(lv["hits"] / lv["n"], 4),
                         "avg_prob": round(lv["sum_prob"] / lv["n"], 4)}
    return sorted(rows.values(), key=lambda r: r["label"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--offline", action="store_true", help="usar solo datos en caché")
    parser.add_argument("--no-log", action="store_true", help="no escribir en el registro de predicciones")
    parser.add_argument("--root", type=Path, default=None, help="raíz del proyecto (tests)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    report = RunReport()
    try:
        run(load_settings(args.root), offline=args.offline, write_log=not args.no_log, report=report)
    except Exception as exc:
        report.warn(f"El pipeline falló: {exc!r}")
        report.write_github_summary()
        raise
    report.write_github_summary()
    print(report.to_markdown())
    return 0


if __name__ == "__main__":
    sys.exit(main())
