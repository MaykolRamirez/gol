"""Variables de forma calculadas SOLO con partidos anteriores a una fecha de corte.

Toda función recibe `before`: nunca mira partidos con kickoff >= before. Los tests
de tests/test_features.py verifican esta regla (es la principal fuente de fuga de datos).
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass
class TeamRecord:
    played: int = 0
    won: int = 0
    drawn: int = 0
    lost: int = 0
    gf: int = 0
    ga: int = 0

    @property
    def points(self) -> int:
        return 3 * self.won + self.drawn

    def as_dict(self) -> dict[str, int]:
        return {
            "played": self.played, "won": self.won, "drawn": self.drawn, "lost": self.lost,
            "gf": self.gf, "ga": self.ga, "points": self.points,
        }


def team_matches(
    results: pd.DataFrame, team: str, before: pd.Timestamp, venue: str | None = None
) -> pd.DataFrame:
    """Partidos de `team` anteriores a `before`, desde su punto de vista (más reciente primero).

    venue: None (todos), "home" o "away".
    """
    past = results[results["kickoff"] < before]
    rows = []
    if venue in (None, "home"):
        h = past[past["home"] == team]
        rows.append(pd.DataFrame({
            "kickoff": h["kickoff"], "opponent": h["away"], "venue": "home",
            "gf": h["hg"], "ga": h["ag"], "season": h["season"],
        }))
    if venue in (None, "away"):
        a = past[past["away"] == team]
        rows.append(pd.DataFrame({
            "kickoff": a["kickoff"], "opponent": a["home"], "venue": "away",
            "gf": a["ag"], "ga": a["hg"], "season": a["season"],
        }))
    df = pd.concat(rows, ignore_index=True).sort_values("kickoff", ascending=False)
    df["result"] = ["W" if g > c else "D" if g == c else "L" for g, c in zip(df["gf"], df["ga"], strict=True)]
    return df.reset_index(drop=True)


def record(df: pd.DataFrame) -> TeamRecord:
    r = TeamRecord()
    for res, gf, ga in zip(df["result"], df["gf"], df["ga"], strict=True):
        r.played += 1
        r.gf += int(gf)
        r.ga += int(ga)
        if res == "W":
            r.won += 1
        elif res == "D":
            r.drawn += 1
        else:
            r.lost += 1
    return r


def form_string(df: pd.DataFrame, n: int = 5) -> str:
    """'WWDLW' con el partido más reciente a la izquierda."""
    return "".join(df["result"].head(n))


def unbeaten_streak(df: pd.DataFrame) -> int:
    count = 0
    for res in df["result"]:
        if res == "L":
            break
        count += 1
    return count


def winless_streak(df: pd.DataFrame) -> int:
    count = 0
    for res in df["result"]:
        if res == "W":
            break
        count += 1
    return count


def rest_days(results: pd.DataFrame, team: str, kickoff: pd.Timestamp) -> float | None:
    df = team_matches(results, team, kickoff)
    if df.empty:
        return None
    return (kickoff - df["kickoff"].iloc[0]).total_seconds() / 86400.0
