"""Descarga con caché y tolerancia a fallos.

- Temporadas pasadas: se descargan una vez y se reutilizan desde data/raw (no cambian).
- Temporada en curso y fixtures: se descargan en cada ejecución; si falla la descarga
  se usa la última copia buena en caché y se registra una advertencia.

Los datos crudos NO se suben al repositorio (ver .gitignore): pertenecen a sus fuentes.
En GitHub Actions se conservan entre ejecuciones con actions/cache.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path

import requests

from .config import League, Settings, season_code, season_start_year
from .report import RunReport
from .sources import get_source

USER_AGENT = "gol-predictor/0.1 (proyecto educativo open source)"


def _download(url: str, retries: int = 3, timeout: int = 30) -> str:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            resp = requests.get(url, timeout=timeout, headers={"User-Agent": USER_AGENT})
            resp.raise_for_status()
            # football-data.co.uk sirve latin-1 en archivos antiguos
            return resp.content.decode("utf-8-sig", errors="replace") if _is_utf8(
                resp.content
            ) else resp.content.decode("latin-1")
        except requests.RequestException as exc:
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"No se pudo descargar {url}: {last}")


def _is_utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _cached_fetch(url: str, path: Path, refresh: bool, report: RunReport, offline: bool) -> str | None:
    if path.exists() and (not refresh or offline):
        return path.read_text(encoding="utf-8")
    if offline:
        report.warn(f"Modo offline y sin caché para {path.name}")
        return None
    try:
        text = _download(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return text
    except RuntimeError as exc:
        if path.exists():
            report.warn(f"{exc}. Se usa la copia en caché de {path.name}.")
            return path.read_text(encoding="utf-8")
        report.warn(f"{exc}. Sin copia en caché.")
        return None


def fetch_league(
    settings: Settings,
    league: League,
    report: RunReport,
    now: datetime | None = None,
    offline: bool = False,
) -> dict[int, str]:
    """Devuelve {año_inicio_temporada: texto_csv} para todas las temporadas configuradas."""
    now = now or datetime.now(UTC)
    source = get_source(league.source)
    current = season_start_year(now)
    out: dict[int, str] = {}
    for season in range(league.first_season, current + 1):
        path = settings.paths.raw / source.name / f"{league.code}_{season_code(season)}.csv"
        text = _cached_fetch(
            source.results_url(league, season), path, refresh=(season == current),
            report=report, offline=offline,
        )
        if text is not None:
            out[season] = text
    return out


def fetch_fixtures(
    settings: Settings, source_name: str, report: RunReport, offline: bool = False
) -> str | None:
    source = get_source(source_name)
    path = settings.paths.raw / source.name / "fixtures.csv"
    return _cached_fetch(source.fixtures_url(), path, refresh=True, report=report, offline=offline)
