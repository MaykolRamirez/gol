from __future__ import annotations

import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pipeline.clean import build_results  # noqa: E402
from pipeline.config import load_settings  # noqa: E402
from pipeline.report import RunReport  # noqa: E402

from synthetic import generate  # noqa: E402

NOW = datetime(2026, 12, 18, 11, 0, tzinfo=UTC)


@pytest.fixture(scope="session")
def synthetic_root(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("proj")
    shutil.copytree(ROOT / "config", root / "config")
    # para que la prueba sea rápida se usan menos temporadas
    cfg = (root / "config" / "leagues.yaml").read_text(encoding="utf-8")
    (root / "config" / "leagues.yaml").write_text(
        cfg.replace("first_season: 2014", "first_season: 2019"), encoding="utf-8"
    )
    generate(root, first_season=2019, now=NOW)
    return root


@pytest.fixture(scope="session")
def synthetic_results(synthetic_root) -> pd.DataFrame:
    from pipeline import fetch

    settings = load_settings(synthetic_root)
    league = settings.leagues[0]
    report = RunReport()
    raw = fetch.fetch_league(settings, league, report, now=NOW, offline=True)
    return build_results(raw, league, settings.aliases, report)
