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
        odds = _pick_odds(df)
        out = pd.concat([out.reset_index(drop=True), odds.reset_index(drop=True)], axis=1)
        return out.dropna(subset=["kickoff"]).reset_index(drop=True)


def _empty() -> pd.DataFrame:
    return pd.DataFrame(
        columns=["league", "kickoff", "home", "away", "hg", "ag",
                 "odds_h", "odds_d", "odds_a", "odds_kind"]
    )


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


def _pick_odds(df: pd.DataFrame) -> pd.DataFrame:
    """Para cada fila toma el primer trío de cuotas completo según ODDS_PRIORITY."""
    n = len(df)
    res = pd.DataFrame(
        {
            "odds_h": [float("nan")] * n,
            "odds_d": [float("nan")] * n,
            "odds_a": [float("nan")] * n,
            "odds_kind": [None] * n,
        }
    )
    for cols, kind in ODDS_PRIORITY:
        if not all(c in df.columns for c in cols):
            continue
        vals = df[list(cols)].apply(pd.to_numeric, errors="coerce").to_numpy()
        ok = (~pd.isna(vals).any(axis=1)) & (vals > 1.0).all(axis=1)
        fill = ok & res["odds_kind"].isna().to_numpy()
        res.loc[fill, ["odds_h", "odds_d", "odds_a"]] = vals[fill]
        res.loc[fill, "odds_kind"] = kind
    return res
