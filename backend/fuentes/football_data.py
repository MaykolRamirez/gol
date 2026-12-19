"""Cliente de football-data.org (plan gratuito).

Da la temporada actual (calendario y resultados) de las grandes ligas europeas,
la Champions y algunos torneos de selecciones. No da cuotas ni alineaciones:
las cuotas llegan de The Odds API o las escribes tú.
Devuelve los datos con la misma forma que API-Football para que el resto de la web no cambie.
"""
import time
from urllib.parse import urlencode

import httpx

from .. import config
from .base import SSL_CONTEXTO, ErrorFuente, SinPresupuesto, cache_guardar, cache_leer, registrar_uso, usadas_hoy

ESTADOS = {
    "SCHEDULED": "NS", "TIMED": "NS", "IN_PLAY": "LIVE", "PAUSED": "HT", "LIVE": "LIVE",
    "FINISHED": "FT", "POSTPONED": "PST", "SUSPENDED": "SUSP", "CANCELLED": "CANC", "AWARDED": "AWD",
}


class FootballData:
    nombre = "football_data"
    BASE = "https://api.football-data.org/v4"
    SEPARACION_SEGUNDOS = 6.5  # el plan gratuito permite 10 consultas por minuto
    LIMITE_DIARIO = 1000  # el plan gratuito no tiene límite diario; esto es solo un seguro
    _ultima_consulta = 0.0

    def __init__(self, clave: str):
        self.clave = clave

    def _get(self, ruta: str, params: dict, ttl_minutos: float) -> dict:
        clave_cache = f"fd:{ruta}?{urlencode(sorted(params.items()))}"
        datos = cache_leer(clave_cache, ttl_minutos)
        if datos is not None:
            return datos
        if usadas_hoy(self.nombre) >= self.LIMITE_DIARIO:
            raise SinPresupuesto("se alcanzó el máximo de consultas de hoy a football-data.org")
        espera = self.SEPARACION_SEGUNDOS - (time.monotonic() - FootballData._ultima_consulta)
        if espera > 0:
            time.sleep(espera)
        FootballData._ultima_consulta = time.monotonic()
        try:
            r = httpx.get(self.BASE + ruta, params=params, headers={"X-Auth-Token": self.clave},
                          timeout=30, verify=SSL_CONTEXTO)
        except httpx.HTTPError as e:
            raise ErrorFuente(f"no se pudo conectar con football-data.org ({e})") from e
        registrar_uso(self.nombre)
        if r.status_code == 429:
            raise ErrorFuente("football-data.org pidió esperar: demasiadas consultas por minuto")
        if r.status_code in (401, 403):
            raise ErrorFuente("football-data.org rechazó la consulta: revisa tu clave o si tu plan incluye esta competición")
        if r.status_code != 200:
            raise ErrorFuente(f"football-data.org respondió HTTP {r.status_code}")
        datos = r.json()
        cache_guardar(clave_cache, datos)
        return datos

    @staticmethod
    def _codigo(liga: int) -> str | None:
        comp = next((c for c in config.competiciones() if c["id"] == liga), None)
        return comp.get("football_data") if comp else None

    @staticmethod
    def _convertir(m: dict, liga: int | None) -> dict | None:
        local, visitante = m.get("homeTeam") or {}, m.get("awayTeam") or {}
        if not local.get("id") or not visitante.get("id"):
            return None  # cruces de eliminatorias todavía sin equipos
        score = m.get("score") or {}
        # Las apuestas se resuelven a los 90 minutos: si hubo prórroga se usa el tiempo reglamentario.
        noventa = score.get("regularTime") if score.get("duration", "REGULAR") != "REGULAR" else None
        noventa = noventa or score.get("fullTime") or {}
        arbitros = [a.get("name") for a in (m.get("referees") or []) if a.get("type", "REFEREE") == "REFEREE"]
        goles = {"home": noventa.get("home"), "away": noventa.get("away")}
        return {
            "fixture": {"id": m["id"], "date": m["utcDate"], "status": {"short": ESTADOS.get(m.get("status"), "NS")},
                        "referee": arbitros[0] if arbitros else None},
            "league": {"id": liga, "season": None},
            "teams": {"home": {"id": local["id"], "name": local.get("name") or local.get("shortName")},
                      "away": {"id": visitante["id"], "name": visitante.get("name") or visitante.get("shortName")}},
            "goals": goles,
            "score": {"fulltime": goles},
        }

    # Misma interfaz que ApiFootball
    def partidos_temporada(self, liga: int, temporada: int) -> list[dict]:
        codigo = self._codigo(liga)
        if not codigo:
            raise ErrorFuente("no hay una fuente gratuita con la temporada actual para esta competición; queda en pausa")
        datos = self._get(f"/competitions/{codigo}/matches", {"season": temporada}, ttl_minutos=720)
        return [p for p in (self._convertir(m, liga) for m in datos.get("matches", [])) if p]

    def partidos_por_ids(self, ids: list[int]) -> list[dict]:
        salida = []
        for i in range(0, len(ids), 20):
            datos = self._get("/matches", {"ids": ",".join(map(str, ids[i : i + 20]))}, ttl_minutos=15)
            salida.extend(p for p in (self._convertir(m, None) for m in datos.get("matches", [])) if p)
        return salida

    def cuotas(self, liga: int, temporada: int, fecha: str) -> list[dict]:
        return []  # football-data.org no da cuotas

    def alineacion(self, partido_id: int) -> bool:
        return False  # no disponible en el plan gratuito
