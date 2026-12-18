"""Carga de configuración y rutas del proyecto."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class League:
    id: str
    name: str
    country: str
    source: str
    code: str
    first_season: int
    timezone: str
    backtest_seasons: int = 3


@dataclass(frozen=True)
class Paths:
    root: Path

    @property
    def config(self) -> Path:
        return self.root / "config"

    @property
    def raw(self) -> Path:
        return self.root / "data" / "raw"

    @property
    def predictions_log(self) -> Path:
        return self.root / "data" / "predictions" / "log.jsonl"

    @property
    def tickets_log(self) -> Path:
        return self.root / "data" / "tickets" / "log.jsonl"

    @property
    def web_data(self) -> Path:
        return self.root / "web" / "data"


@dataclass
class Settings:
    paths: Paths
    leagues: list[League]
    model: dict[str, Any]
    aliases: dict[str, str] = field(default_factory=dict)


def load_settings(root: Path | None = None) -> Settings:
    paths = Paths(root or ROOT)
    with open(paths.config / "leagues.yaml", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    aliases_file = paths.config / "team_aliases.yaml"
    aliases: dict[str, str] = {}
    if aliases_file.exists():
        with open(aliases_file, encoding="utf-8") as fh:
            aliases = yaml.safe_load(fh) or {}
    leagues = [League(id=lid, **cfg["leagues"][lid]) for lid in cfg["active"]]
    return Settings(paths=paths, leagues=leagues, model=cfg["model"], aliases=aliases)


def season_start_year(when: datetime) -> int:
    """Temporadas europeas: de julio a junio. Diciembre 2026 -> 2026 (temporada 2026/27)."""
    return when.year if when.month >= 7 else when.year - 1


def season_code(start_year: int) -> str:
    """2026 -> '2627', el formato de las URLs de football-data.co.uk."""
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"
