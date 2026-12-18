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
from .prediction_log import append_predictions, read_log, verify_chain
from .report import RunReport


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
        pperf = evaluate.picks_performance(picks_bt, picks_cfg["top_n"], labels, exclude)
        pperf["excluded"] = [labels.get(k, k) for k in sorted(exclude)]
        perf_leagues[-1]["picks"] = pperf
        if pperf.get("n"):
            o = pperf["overall"]
            report.info(f"{league.name} · top {picks_cfg['top_n']} semanal en el backtest: acertó "
                        f"{o['hit_rate']:.1%} (probabilidad media {o['avg_prob']:.1%}, {o['n']} sucesos)")
        for p in preds:
            for key, block in p["stats"].items():
                block["reliability"] = reliability.get(key)
            p["goals"]["reliability"] = reliability.get("goals")
            chosen = select_match_picks(
                base_rates.annotate(p.pop("_events")), picks_cfg["min_prob"], picks_cfg["max_prob"],
                picks_cfg["per_match"], exclude, picks_cfg.get("min_lift", 0.0),
            )
            k = (pperf.get("shrink") or {}).get("k", 1.0)
            p["picks"] = []
            for e in chosen:
                band = band_of(e.prob)
                d = e.as_dict(p["home"], p["away"], units)
                # "prob" publicada = corregida por el sesgo de selección; "prob_model" = la del modelo
                d["prob_model"] = d["prob"]
                if e.base is not None:
                    d["prob"] = round(float(e.base + k * (e.prob - e.base)), 4)
                p["picks"].append({
                    **d, "band": band,
                    "track": pperf.get("by_group_band", {}).get(f"{e.group}|{band}"),
                    "group_label": labels.get(e.group, e.group),
                })
        report.info(f"{league.name}: {len(preds)} próximos partidos pronosticados")
        all_predictions += preds
        all_results.append(results)
        teams += teams_payload(league.id, results, elo_ratings, elo_hist, dc, now_ts, stats_markets)
        leagues_meta.append({"id": league.id, "name": league.name, "country": league.country})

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
