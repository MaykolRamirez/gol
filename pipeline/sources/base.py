"""Interfaz común de las fuentes de datos."""

from __future__ import annotations

from typing import Protocol

import pandas as pd

from ..config import League


class Source(Protocol):
    name: str

    def results_url(self, league: League, season_start: int) -> str:
        """URL del archivo de resultados de una temporada."""
        ...

    def fixtures_url(self) -> str:
        """URL del archivo de próximos partidos."""
        ...

    def parse(self, text: str, league: League) -> pd.DataFrame:
        """Convierte el archivo crudo al formato canónico (ver clean.CANONICAL_COLUMNS)."""
        ...
