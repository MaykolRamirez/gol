"""Adaptador de football-data.co.uk.

- Resultados: https://www.football-data.co.uk/mmz4281/{2627}/{E0}.csv
- Próximos partidos (todas las ligas principales): https://www.football-data.co.uk/fixtures.csv

Las fechas vienen como dd/mm/yy o dd/mm/yyyy y la hora (cuando existe) en hora del Reino Unido.
Las cuotas de cierre se prefieren a las de apertura porque son el punto de referencia más exigente.
"""

from __future__ import annotations

import pandas as pd

from ..config import League, season_code

BASE = "https://www.football-data.co.uk"

# Orden de preferencia de cuotas: (columnas H/D/A, tipo)
ODDS_PRIORITY: list[tuple[tuple[str, str, str], str]] = [
    (("PSCH", "PSCD", "PSCA"), "closing_pinnacle"),
    (("AvgCH", "AvgCD", "AvgCA"), "closing_avg"),
    (("B365CH", "B365CD", "B365CA"), "closing_b365"),
    (("PSH", "PSD", "PSA"), "pre_pinnacle"),
    (("AvgH", "AvgD", "AvgA"), "pre_avg"),
    (("BbAvH", "BbAvD", "BbAvA"), "pre_avg"),
    (("B365H", "B365D", "B365A"), "pre_b365"),
]


class FootballDataCoUk:
    name = "football_data_couk"

    def results_url(self, league: League, season_start: int) -> str:
        return f"{BASE}/mmz4281/{season_code(season_start)}/{league.code}.csv"

    def fixtures_url(self) -> str:
        return f"{BASE}/fixtures.csv"

    def parse(self, text: str, league: League) -> pd.DataFrame:
        from io import StringIO

        try:
            df = pd.read_csv(StringIO(text), on_bad_lines="skip")
        except pd.errors.EmptyDataError:
            return _empty()
        if not {"Date", "HomeTeam", "AwayTeam"} <= {str(c).strip().lstrip("\ufeff") for c in df}:
            return _empty()
        df.columns = [str(c).strip().lstrip("\ufeff") for c in df.columns]
        if "Div" in df.columns:
            df = df[df["Div"] == league.code]
        df = df.dropna(subset=["HomeTeam", "AwayTeam", "Date"])
        if df.empty:
            return _empty()

        kickoff = _parse_kickoff(df, league.timezone)
        out = pd.DataFrame(
            {
                "league": league.id,
                "kickoff": kickoff,
                "home": df["HomeTeam"].astype(str).str.strip(),
                "away": df["AwayTeam"].astype(str).str.strip(),
                "hg": pd.to_numeric(df.get("FTHG"), errors="coerce") if "FTHG" in df else pd.NA,
                "ag": pd.to_numeric(df.get("FTAG"), errors="coerce") if "FTAG" in df else pd.NA,
            }
        )
        for src, dst in STAT_COLUMNS.items():
            out[dst] = (
                pd.to_numeric(df[src], errors="coerce").to_numpy() if src in df.columns else float("nan")
            )
        out["referee"] = df["Referee"].astype(str).str.strip().to_numpy() if "Referee" in df else None
        odds = _pick_odds(df, ODDS_PRIORITY, ["odds_h", "odds_d", "odds_a"], "odds_kind")
        ou = _pick_odds(df, OU25_PRIORITY, ["odds_over25", "odds_under25"], "odds_ou_kind")
        out = pd.concat(
            [out.reset_index(drop=True), odds.reset_index(drop=True), ou.reset_index(drop=True)], axis=1
        )
        return out.dropna(subset=["kickoff"]).reset_index(drop=True)


# Estadísticas del partido (ligas principales de football-data.co.uk) → nombre canónico
STAT_COLUMNS = {
    "HTHG": "ht_hg", "HTAG": "ht_ag",
    "HS": "shots_h", "AS": "shots_a",
    "HST": "sot_h", "AST": "sot_a",
    "HC": "corners_h", "AC": "corners_a",
    "HY": "yellow_h", "AY": "yellow_a",
    "HR": "red_h", "AR": "red_a",
}

# Cuotas de más/menos de 2.5 goles, de cierre primero
OU25_PRIORITY: list[tuple[tuple[str, ...], str]] = [
    (("PC>2.5", "PC<2.5"), "closing_pinnacle"),
    (("AvgC>2.5", "AvgC<2.5"), "closing_avg"),
    (("B365C>2.5", "B365C<2.5"), "closing_b365"),
    (("P>2.5", "P<2.5"), "pre_pinnacle"),
    (("Avg>2.5", "Avg<2.5"), "pre_avg"),
    (("BbAv>2.5", "BbAv<2.5"), "pre_avg"),
    (("B365>2.5", "B365<2.5"), "pre_b365"),
]

OUTPUT_COLUMNS = [
    "league", "kickoff", "home", "away", "hg", "ag", *STAT_COLUMNS.values(), "referee",
    "odds_h", "odds_d", "odds_a", "odds_kind", "odds_over25", "odds_under25", "odds_ou_kind",
]


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=OUTPUT_COLUMNS)


def _parse_kickoff(df: pd.DataFrame, tz: str) -> pd.Series:
    dates = df["Date"].astype(str).str.strip()
    parsed = pd.to_datetime(dates, format="%d/%m/%Y", errors="coerce")
    short = parsed.isna()
    parsed[short] = pd.to_datetime(dates[short], format="%d/%m/%y", errors="coerce")
    if "Time" in df.columns:
        times = df["Time"].astype(str).str.strip().where(df["Time"].notna(), "15:00")
    else:
        times = pd.Series("15:00", index=df.index)
    times = times.where(times.str.match(r"^\d{1,2}:\d{2}$"), "15:00")
    local = pd.to_datetime(
        parsed.dt.strftime("%Y-%m-%d") + " " + times, format="%Y-%m-%d %H:%M", errors="coerce"
    )
    return local.dt.tz_localize(tz, ambiguous="NaT", nonexistent="shift_forward").dt.tz_convert(
        "UTC"
    )


def _pick_odds(
    df: pd.DataFrame, priority: list, out_cols: list[str], kind_col: str
) -> pd.DataFrame:
    """Para cada fila toma el primer grupo de cuotas completo según `priority`."""
    n = len(df)
    res = pd.DataFrame({c: [float("nan")] * n for c in out_cols})
    res[kind_col] = [None] * n
    for cols, kind in priority:
        if not all(c in df.columns for c in cols):
            continue
        vals = df[list(cols)].apply(pd.to_numeric, errors="coerce").to_numpy()
        ok = (~pd.isna(vals).any(axis=1)) & (vals > 1.0).all(axis=1)
        fill = ok & res[kind_col].isna().to_numpy()
        res.loc[fill, out_cols] = vals[fill]
        res.loc[fill, kind_col] = kind
    return res
