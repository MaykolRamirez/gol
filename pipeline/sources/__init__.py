"""Adaptadores por fuente de datos. Todos devuelven el CSV crudo como texto."""

from __future__ import annotations

from .base import Source
from .football_data_couk import FootballDataCoUk

SOURCES: dict[str, type[Source]] = {
    "football_data_couk": FootballDataCoUk,
}


def get_source(name: str) -> Source:
    try:
        return SOURCES[name]()
    except KeyError as exc:
        raise ValueError(f"Fuente desconocida: {name!r}. Disponibles: {sorted(SOURCES)}") from exc
