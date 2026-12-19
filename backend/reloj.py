"""Hora de la aplicación.

Todas las fechas se guardan en UTC con formato ISO (2026-11-09T20:00:00Z).
En modo demo se puede adelantar el reloj para simular que pasan las horas.
"""
from datetime import date, datetime, time, timedelta, timezone

from . import config

TZ_LOCAL = timezone(timedelta(hours=config.ZONA_HORARIA_UTC))
_desfase_minutos = 0.0


def establecer_desfase(minutos: float) -> None:
    global _desfase_minutos
    _desfase_minutos = float(minutos)


def desfase() -> float:
    return _desfase_minutos


def ahora() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=_desfase_minutos)


def iso(momento: datetime | None = None) -> str:
    momento = momento or ahora()
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def leer(texto: str) -> datetime:
    momento = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento


def hoy_local() -> date:
    return ahora().astimezone(TZ_LOCAL).date()


def inicio_dia_local(dia: date | None = None) -> datetime:
    dia = dia or hoy_local()
    return datetime.combine(dia, time(0, 0), tzinfo=TZ_LOCAL).astimezone(timezone.utc)
