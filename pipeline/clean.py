"""Normalización y validación de partidos al formato canónico.

Columnas canónicas:
    match_id, league, season, kickoff (UTC), home, away, hg, ag,
    odds_h, odds_d, odds_a, odds_kind
"""

from __future__ import annotations

import re
import unicodedata

import pandas as pd

from .config import League, season_start_year
from .report import RunReport
from .sources import get_source

CANONICAL_COLUMNS = [
    "match_id", "league", "season", "kickoff", "home", "away", "hg", "ag",
    "odds_h", "odds_d", "odds_a", "odds_kind",
]


def slug(name: str) -> str:
    """'Nottingham Forest' -> 'nottingham-forest' (IDs estables y sin colisiones)."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def make_match_id(league: str, kickoff: pd.Timestamp, home: str, away: str) -> str:
    return f"{league}-{kickoff:%Y-%m-%d}-{slug(home)}-{slug(away)}"


def normalize(df: pd.DataFrame, aliases: dict[str, str]) -> pd.DataFrame:
    df = df.copy()
    df["home"] = df["home"].replace(aliases)
    df["away"] = df["away"].replace(aliases)
    df["season"] = df["kickoff"].map(lambda k: season_start_year(k.to_pydatetime()))
    df["match_id"] = [
        make_match_id(lg, k, h, a)
        for lg, k, h, a in zip(df["league"], df["kickoff"], df["home"], df["away"], strict=True)
    ]
    for c in ("odds_h", "odds_d", "odds_a"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df[CANONICAL_COLUMNS]


def build_results(
    raw_by_season: dict[int, str], league: League, aliases: dict[str, str], report: RunReport
) -> pd.DataFrame:
    """Une todas las temporadas, deja solo partidos jugados y valida."""
    source = get_source(league.source)
    frames = []
    for season, text in sorted(raw_by_season.items()):
        try:
            frames.append(source.parse(text, league))
        except Exception as exc:  # una temporada corrupta no debe tumbar todo
            report.warn(f"{league.id} {season}: no se pudo interpretar el CSV ({exc})")
    if not frames:
        return pd.DataFrame(columns=CANONICAL_COLUMNS)
    df = normalize(pd.concat(frames, ignore_index=True), aliases)
    df = df.dropna(subset=["hg", "ag"])
    df["hg"] = df["hg"].astype(int)
    df["ag"] = df["ag"].astype(int)
    df = validate_results(df, report)
    return df.sort_values(["kickoff", "match_id"]).reset_index(drop=True)


def validate_results(df: pd.DataFrame, report: RunReport) -> pd.DataFrame:
    """Reglas de calidad de datos. Las filas inválidas se descartan con advertencia."""
    bad = (df["hg"] < 0) | (df["ag"] < 0) | (df["hg"] > 15) | (df["ag"] > 15)
    bad |= df["home"] == df["away"]
    if bad.any():
        report.warn(f"Se descartan {int(bad.sum())} partidos con datos imposibles")
        df = df[~bad]
    dup = df.duplicated("match_id", keep="last")
    if dup.any():
        report.warn(f"Se eliminan {int(dup.sum())} partidos duplicados")
        df = df[~dup]
    return df


def build_fixtures(
    text: str | None, league: League, aliases: dict[str, str], now: pd.Timestamp
) -> pd.DataFrame:
    """Próximos partidos (aún no iniciados) de una liga."""
    if not text:
        return pd.DataFrame(columns=CANONICAL_COLUMNS)
    df = get_source(league.source).parse(text, league)
    if df.empty:
        return pd.DataFrame(columns=CANONICAL_COLUMNS)
    df = normalize(df, aliases)
    df = df[df["kickoff"] > now]
    return df.drop_duplicates("match_id").sort_values("kickoff").reset_index(drop=True)
