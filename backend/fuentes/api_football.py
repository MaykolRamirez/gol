"""Cliente de API-Football (https://www.api-football.com).

Cada consulta se guarda en caché para no gastar el límite diario del plan gratuito.
"""
import time
from urllib.parse import urlencode

import httpx

from .base import SSL_CONTEXTO, ErrorFuente, SinPresupuesto, cache_guardar, cache_leer, registrar_uso, usadas_hoy


class ApiFootball:
    nombre = "api_football"
    BASE = "https://v3.football.api-sports.io"
    SEPARACION_SEGUNDOS = 7
    _ultima_consulta = 0.0

    def __init__(self, clave: str, limite_diario: int, reserva: int):
        self.clave = clave
        self.limite = limite_diario
        self.reserva = reserva

    def _get(self, ruta: str, params: dict, ttl_minutos: float, prioridad: str = "normal") -> dict:
        clave_cache = f"af:{ruta}?{urlencode(sorted(params.items()))}"
        datos = cache_leer(clave_cache, ttl_minutos)
        if datos is not None:
            return datos
        # La reserva queda para actualizar resultados de tus boletos (prioridad alta).
        limite = self.limite if prioridad == "alta" else self.limite - self.reserva
        if usadas_hoy(self.nombre) >= limite:
            raise SinPresupuesto("se agotaron las consultas de hoy de API-Football")
        # El plan gratuito también limita las consultas por minuto: se deja un espacio entre cada una.
        espera = self.SEPARACION_SEGUNDOS - (time.monotonic() - ApiFootball._ultima_consulta)
        if espera > 0:
            time.sleep(espera)
        ApiFootball._ultima_consulta = time.monotonic()
        try:
            r = httpx.get(self.BASE + ruta, params=params, headers={"x-apisports-key": self.clave}, timeout=30,
                          verify=SSL_CONTEXTO)
        except httpx.HTTPError as e:
            raise ErrorFuente(f"no se pudo conectar con API-Football ({e})") from e
        registrar_uso(self.nombre)
        if r.status_code != 200:
            raise ErrorFuente(f"API-Football respondió HTTP {r.status_code}")
        datos = r.json()
        errores = datos.get("errors")
        if errores:
            raise ErrorFuente(f"API-Football: {errores}")
        cache_guardar(clave_cache, datos)
        return datos

    def partidos_temporada(self, liga: int, temporada: int) -> list[dict]:
        """Todos los partidos de la temporada: los jugados (para el modelo) y los próximos."""
        # Dos veces al día basta: los resultados de tus partidos se piden aparte, por id.
        return self._get("/fixtures", {"league": liga, "season": temporada}, ttl_minutos=720)["response"]

    def partidos_por_ids(self, ids: list[int]) -> list[dict]:
        salida = []
        for i in range(0, len(ids), 20):
            grupo = ids[i : i + 20]
            datos = self._get("/fixtures", {"ids": "-".join(map(str, grupo))}, ttl_minutos=15, prioridad="alta")
            salida.extend(datos["response"])
        return salida

    def cuotas(self, liga: int, temporada: int, fecha: str) -> list[dict]:
        salida, pagina, total = [], 1, 1
        while pagina <= total and pagina <= 5:
            datos = self._get(
                "/odds", {"league": liga, "season": temporada, "date": fecha, "page": pagina}, ttl_minutos=90
            )
            salida.extend(datos.get("response", []))
            total = (datos.get("paging") or {}).get("total", 1) or 1
            pagina += 1
        return salida

    def alineacion(self, partido_id: int) -> bool:
        respuesta = self._get("/fixtures/lineups", {"fixture": partido_id}, ttl_minutos=20)["response"]
        return len(respuesta) >= 2 and all(len(eq.get("startXI") or []) >= 11 for eq in respuesta)
