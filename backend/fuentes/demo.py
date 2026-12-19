"""Fuente simulada para probar la web sin API.

Imita las respuestas de API-Football con equipos inventados: 12 equipos por
competición activa, un partido por equipo cada día y resultados simulados. También
imita los CSV de football-data.co.uk (córners, faltas, tarjetas, tiros) para las
competiciones que tienen código "uk". Los datos son de ejemplo.
"""
import json
import math
import random
from datetime import datetime, timedelta, timezone

from .. import config, reloj

EQUIPOS = 12
PARTIDOS_POR_JORNADA = EQUIPOS // 2
DIAS_HISTORIAL = 16
# estadística: (media del local, media del visitante, columnas de la tabla)
ESTADISTICAS = {
    "corners": (5.6, 4.4, "corners_l", "corners_v"),
    "faltas": (11.5, 12.0, "faltas_l", "faltas_v"),
    "amarillas": (1.9, 2.2, "amarillas_l", "amarillas_v"),
    "tiros": (13.5, 11.0, "tiros_l", "tiros_v"),
    "tiros_puerta": (4.8, 3.9, "tiros_puerta_l", "tiros_puerta_v"),
}
PREFIJOS = ["Atlético", "Deportivo", "Real", "Sporting", "Unión", "Racing", "Club", "Juventud"]
NOMBRES = ["Norte", "Sur", "Oriente", "Poniente", "Andino", "Pacífico", "Central", "Costa",
           "Sierra", "Valle", "Puerto", "Llanura", "Río", "Monte", "Bahía", "Frontera"]
MEDIA_LOCAL, MEDIA_VISITANTE = 1.50, 1.15


def _rng(*partes) -> random.Random:
    return random.Random("|".join(str(p) for p in partes))


def _poisson(rng: random.Random, lam: float) -> int:
    limite, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limite:
            return k
        k += 1


class FuenteDemo:
    nombre = "demo"

    def __init__(self):
        self._equipos_cache = {}
        self._archivo = config.DIR_DATOS / "demo_estado.json"
        try:
            self._estado = json.loads(self._archivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._estado = {"inicio_dia": {}}

    def _guardar_estado(self) -> None:
        self._archivo.parent.mkdir(parents=True, exist_ok=True)
        self._archivo.write_text(json.dumps(self._estado), encoding="utf-8")

    def _equipos(self, liga: int) -> list[dict]:
        if liga not in self._equipos_cache:
            rng = _rng("equipos", liga)
            nombres = [f"{a} {b}" for a in PREFIJOS for b in NOMBRES]
            rng.shuffle(nombres)
            self._equipos_cache[liga] = [
                {"id": liga * 100 + i, "nombre": nombres[i],
                 "ataque": math.exp(rng.gauss(0, 0.22)), "defensa": math.exp(rng.gauss(0, 0.18)),
                 # cada equipo tiene su estilo: cuánto genera y cuánto concede de cada estadística
                 "estilo": {s: (math.exp(rng.gauss(0, 0.2)), math.exp(rng.gauss(0, 0.15))) for s in ESTADISTICAS}}
                for i in range(EQUIPOS)
            ]
        return self._equipos_cache[liga]

    def _hoy(self) -> int:
        return reloj.hoy_local().toordinal()

    def _inicio_jornada(self, ordinal: int) -> datetime:
        clave = str(ordinal)
        if ordinal == self._hoy() and clave not in self._estado["inicio_dia"]:
            # Los partidos de hoy empiezan 45 minutos después de abrir la web por primera vez.
            self._estado["inicio_dia"][clave] = reloj.iso(reloj.ahora() + timedelta(minutes=45))
            self._guardar_estado()
        if clave in self._estado["inicio_dia"]:
            return reloj.leer(self._estado["inicio_dia"][clave])
        d = datetime.fromordinal(ordinal)
        return datetime(d.year, d.month, d.day, 17, 0, tzinfo=timezone.utc)

    def _jornada(self, liga: int, ordinal: int) -> list[tuple[int, int]]:
        rng = _rng("jornada", liga, ordinal)
        orden = list(range(EQUIPOS))
        rng.shuffle(orden)
        return [(orden[2 * k], orden[2 * k + 1]) for k in range(PARTIDOS_POR_JORNADA)]

    @staticmethod
    def _id(liga: int, ordinal: int, k: int) -> int:
        return liga * 10_000_000 + (ordinal % 100_000) * 100 + k

    def _decodificar(self, pid: int) -> tuple[int, int, int]:
        liga, corto, k = pid // 10_000_000, (pid // 100) % 100_000, pid % 100
        hoy = self._hoy()
        return liga, hoy - ((hoy - corto) % 100_000), k

    def _lambdas(self, liga: int, h: int, a: int) -> tuple[float, float]:
        eq = self._equipos(liga)
        return (MEDIA_LOCAL * eq[h]["ataque"] * eq[a]["defensa"],
                MEDIA_VISITANTE * eq[a]["ataque"] * eq[h]["defensa"])

    def _partido(self, liga: int, ordinal: int, k: int) -> dict:
        eq = self._equipos(liga)
        h, a = self._jornada(liga, ordinal)[k]
        pid = self._id(liga, ordinal, k)
        inicio = self._inicio_jornada(ordinal) + timedelta(minutes=10 * (k + PARTIDOS_POR_JORNADA * (liga % 7)))
        ahora = reloj.ahora()
        goles, estado = {"home": None, "away": None}, "NS"
        if ahora >= inicio + timedelta(minutes=115):
            lh, la = self._lambdas(liga, h, a)
            rng = _rng("goles", pid)
            goles, estado = {"home": _poisson(rng, lh), "away": _poisson(rng, la)}, "FT"
        elif ahora >= inicio:
            estado = "1H"
        return {
            "fixture": {"id": pid, "date": reloj.iso(inicio), "status": {"short": estado}, "referee": None},
            "league": {"id": liga, "season": None},
            "teams": {"home": {"id": eq[h]["id"], "name": eq[h]["nombre"]},
                      "away": {"id": eq[a]["id"], "name": eq[a]["nombre"]}},
            "goals": goles,
            "score": {"fulltime": goles},
        }

    # Misma interfaz que ApiFootball
    def partidos_temporada(self, liga: int, temporada: int) -> list[dict]:
        hoy = self._hoy()
        return [self._partido(liga, o, k) for o in range(hoy - DIAS_HISTORIAL, hoy + 1)
                for k in range(PARTIDOS_POR_JORNADA)]

    def partidos_por_ids(self, ids: list[int]) -> list[dict]:
        return [self._partido(*self._decodificar(i)) for i in ids]

    def alineacion(self, partido_id: int) -> bool:
        fx = self._partido(*self._decodificar(partido_id))
        return reloj.ahora() >= reloj.leer(fx["fixture"]["date"]) - timedelta(minutes=60)

    # Misma interfaz que FootballDataUK
    def estadisticas(self, codigo: str, temporada: int) -> list[dict]:
        liga = next((c["id"] for c in config.competiciones() if c.get("uk") == codigo), None)
        if liga is None:
            return []
        eq = self._equipos(liga)
        salida = []
        for fx in self.partidos_temporada(liga, temporada):
            if fx["fixture"]["status"]["short"] != "FT":
                continue
            pid = fx["fixture"]["id"]
            _, ordinal, k = self._decodificar(pid)
            h, a = self._jornada(liga, ordinal)[k]
            rng = _rng("estadisticas", pid)
            fila = {"fecha": fx["fixture"]["date"][:10], "local": eq[h]["nombre"], "visitante": eq[a]["nombre"],
                    "gl": fx["goals"]["home"], "gv": fx["goals"]["away"],
                    "goles_1t_l": min(fx["goals"]["home"], _poisson(rng, 0.6)),
                    "goles_1t_v": min(fx["goals"]["away"], _poisson(rng, 0.5)),
                    "rojas_l": 0, "rojas_v": 0}
            for s, (media_l, media_v, col_l, col_v) in ESTADISTICAS.items():
                genera_l, concede_l = eq[h]["estilo"][s]
                genera_v, concede_v = eq[a]["estilo"][s]
                fila[col_l] = _poisson(rng, media_l * genera_l * concede_v)
                fila[col_v] = _poisson(rng, media_v * genera_v * concede_l)
            fila.update(cierre_local=None, cierre_empate=None, cierre_visitante=None, cierre_mas25=None, cierre_menos25=None)
            salida.append(fila)
        return salida
