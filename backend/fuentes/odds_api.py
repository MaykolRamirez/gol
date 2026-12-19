"""Cliente de The Odds API (https://the-odds-api.com): cuotas de resultado y goles de varias casas.

Plan gratuito: unos 500 créditos al mes. Cada consulta con mercados h2h y totals en
la región eu cuesta 2 créditos. La lista de deportes (/sports) no gasta créditos.

Los créditos se reparten por mes, no por día: cada día se calcula un cupo con los
créditos que quedan y los días que faltan para la renovación. Así lo que no se usa
un martes tranquilo queda para el sábado, y siempre queda un mínimo para cada día.
"""
import calendar
import math
from datetime import date, datetime, timezone

import httpx

from .. import config
from ..db import guardar_estado, leer_estado, tx
from .base import SSL_CONTEXTO, ErrorFuente, SinPresupuesto, cache_guardar, cache_leer, registrar_uso, usadas_hoy

COSTO_POR_CONSULTA = 2  # mercados h2h + totals en una región
MINIMO_DIARIO = 2  # consultas que se guardan para cada día que falta
FACTOR_DIA_CARGADO = 1.6  # permite gastar más que el promedio en días con muchos partidos


def dias_hasta_renovacion(hoy: date, dia_renovacion: int) -> int:
    """Días que faltan (contando hoy) hasta la próxima renovación de créditos."""
    def renovacion(anio: int, mes: int) -> date:
        return date(anio, mes, min(dia_renovacion, calendar.monthrange(anio, mes)[1]))

    proxima = renovacion(hoy.year, hoy.month)
    if proxima <= hoy:
        anio, mes = (hoy.year + 1, 1) if hoy.month == 12 else (hoy.year, hoy.month + 1)
        proxima = renovacion(anio, mes)
    return (proxima - hoy).days


def calcular_cupo(creditos_restantes: float, dias: int) -> int:
    """Consultas permitidas hoy según los créditos que quedan y los días hasta la renovación."""
    consultas = int(creditos_restantes) // COSTO_POR_CONSULTA
    if consultas <= 0:
        return 0
    dias = max(1, dias)
    reserva = (dias - 1) * MINIMO_DIARIO
    cupo = min(math.ceil(consultas / dias * FACTOR_DIA_CARGADO), consultas - reserva)
    return max(cupo, min(MINIMO_DIARIO, consultas))


def cupo_hoy(fijar: bool = True) -> int:
    """Cupo del día (UTC). Se calcula con la primera consulta del día y queda fijo hasta mañana.

    Con fijar=False solo se consulta (para mostrarlo en pantalla) sin dejarlo fijado.
    """
    hoy = datetime.now(timezone.utc).date()
    with tx() as c:
        if leer_estado(c, "odds_api_cupo_fecha") == hoy.isoformat():
            return int(leer_estado(c, "odds_api_cupo", "0"))
        restantes = leer_estado(c, "odds_api_restantes")
        if restantes is None:
            cupo = config.ODDS_API_LIMITE_DIARIO  # todavía no sabemos cuántos créditos quedan
        else:
            cupo = calcular_cupo(float(restantes), dias_hasta_renovacion(hoy, config.ODDS_API_DIA_RENOVACION))
        if fijar:
            guardar_estado(c, "odds_api_cupo_fecha", hoy.isoformat())
            guardar_estado(c, "odds_api_cupo", str(cupo))
    return cupo


class OddsApi:
    nombre = "odds_api"
    BASE = "https://api.the-odds-api.com/v4"

    def __init__(self, clave: str, limite_diario: int):
        self.clave = clave
        self.limite = limite_diario

    def cuotas(self, deporte: str, ttl_minutos: float = 120) -> list[dict]:
        clave_cache = f"oa:{deporte}"
        datos = cache_leer(clave_cache, ttl_minutos)
        if datos is not None:
            return datos
        if usadas_hoy(self.nombre) >= cupo_hoy():
            raise SinPresupuesto("se usó el cupo de hoy de The Odds API (los créditos se reparten para que alcancen el mes)")
        try:
            r = httpx.get(
                f"{self.BASE}/sports/{deporte}/odds",
                params={"apiKey": self.clave, "regions": "eu", "markets": "h2h,totals", "oddsFormat": "decimal"},
                timeout=30,
                verify=SSL_CONTEXTO,
            )
        except httpx.HTTPError as e:
            raise ErrorFuente(f"no se pudo conectar con The Odds API ({e})") from e
        registrar_uso(self.nombre)
        restantes = r.headers.get("x-requests-remaining")
        if restantes is not None:
            with tx() as c:
                guardar_estado(c, "odds_api_restantes", restantes)
        if r.status_code == 401:
            raise ErrorFuente("The Odds API rechazó la clave o se acabaron los créditos del mes")
        if r.status_code == 422:
            raise ErrorFuente(f"The Odds API no reconoce el deporte «{deporte}»")
        if r.status_code != 200:
            raise ErrorFuente(f"The Odds API respondió HTTP {r.status_code}")
        datos = r.json()
        cache_guardar(clave_cache, datos)
        return datos

    def deportes(self) -> list[dict]:
        """Lista de deportes disponibles. No gasta créditos."""
        try:
            r = httpx.get(f"{self.BASE}/sports", params={"apiKey": self.clave}, timeout=30, verify=SSL_CONTEXTO)
        except httpx.HTTPError as e:
            raise ErrorFuente(f"no se pudo conectar con The Odds API ({e})") from e
        if r.status_code != 200:
            raise ErrorFuente(f"The Odds API respondió HTTP {r.status_code}: revisa la clave")
        restantes = r.headers.get("x-requests-remaining")
        if restantes is not None:
            with tx() as c:
                guardar_estado(c, "odds_api_restantes", restantes)
        return r.json()
