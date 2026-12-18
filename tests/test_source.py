import pandas as pd

from pipeline.clean import make_match_id, slug
from pipeline.config import League, season_code, season_start_year
from pipeline.sources.football_data_couk import FootballDataCoUk

LEAGUE = League("E0", "Premier League", "Inglaterra", "football_data_couk", "E0", 2014, "Europe/London")

CSV = """Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,B365H,B365D,B365A,PSCH,PSCD,PSCA
E0,16/08/2025,12:30,Arsenal,Chelsea,2,1,2.0,3.5,4.0,2.1,3.4,3.9
E0,20/12/25,15:00,Man United,Spurs,0,0,2.5,3.3,2.9,,,
E0,21/12/2025,,Everton,Fulham,1,3,,,,,,
"""


def test_parse_dates_times_and_timezones():
    df = FootballDataCoUk().parse(CSV, LEAGUE)
    assert len(df) == 3
    # agosto: hora de verano británica (UTC+1) → 11:30 UTC
    assert df.loc[0, "kickoff"] == pd.Timestamp("2025-08-16 11:30", tz="UTC")
    # diciembre: GMT = UTC, año de dos dígitos
    assert df.loc[1, "kickoff"] == pd.Timestamp("2025-12-20 15:00", tz="UTC")
    # sin hora: se asume 15:00 local
    assert df.loc[2, "kickoff"] == pd.Timestamp("2025-12-21 15:00", tz="UTC")


def test_odds_priority_prefers_closing():
    df = FootballDataCoUk().parse(CSV, LEAGUE)
    assert df.loc[0, "odds_kind"] == "closing_pinnacle"
    assert df.loc[0, "odds_h"] == 2.1
    assert df.loc[1, "odds_kind"] == "pre_b365"
    assert pd.isna(df.loc[2, "odds_h"])


def test_fixtures_filter_by_division():
    text = "Div,Date,Time,HomeTeam,AwayTeam\nE0,26/12/2026,15:00,A,B\nSP1,26/12/2026,15:00,C,D\n"
    df = FootballDataCoUk().parse(text, LEAGUE)
    assert list(df["home"]) == ["A"]


def test_empty_or_broken_files_do_not_crash():
    assert FootballDataCoUk().parse("", LEAGUE).empty
    assert FootballDataCoUk().parse("<html>error</html>", LEAGUE).empty


def test_season_helpers_and_ids():
    from datetime import datetime

    assert season_start_year(datetime(2026, 12, 18)) == 2026
    assert season_start_year(datetime(2027, 3, 1)) == 2026
    assert season_code(2026) == "2627"
    assert season_code(1999) == "9900"
    assert slug("Nott'm Forest") == "nott-m-forest"
    mid = make_match_id("E0", pd.Timestamp("2026-12-20", tz="UTC"), "Alianza Atlético", "Universitario")
    assert mid == "E0-2026-12-20-alianza-atletico-universitario"
